// Owns the Relate stores: one in-memory RelateDb per version of the merge (Relate's WebAssembly build).
// The page sends {id, op: "load", db, graph} or {id, op: "run", db, statement, params} and gets {id, envelope}.
const ENGINE = "https://cdn.jsdelivr.net/npm/@relate/relate-wasm@1.0.1/relate.js";

const ready = (async () => {
  const relate = await import(ENGINE);
  await relate.default();
  return relate;
})();
const stores = new Map();

const ident = (s) => "`" + String(s).replaceAll("`", "``") + "`";

// Split exported props into plain values and datetimes, which Cypher must build with datetime().
function split(props) {
  const plain = {}, times = {};
  for (const [k, v] of Object.entries(props)) {
    if (v && typeof v === "object" && "$datetime" in v) times[k] = v.$datetime;
    else plain[k] = v;
  }
  return { plain, times };
}

function sets(times) {
  return Object.keys(times).sort().map((k) => `, x.${ident(k)} = datetime(r.t.${ident(k)})`).join("");
}

// Write a graph with one UNWIND statement per (labels, datetime keys) group, so values stay parameters.
function load(db, graph) {
  const groups = new Map();
  const add = (sig, row, statement) => {
    if (!groups.has(sig)) groups.set(sig, { statement, rows: [] });
    groups.get(sig).rows.push(row);
  };
  for (const n of graph.nodes) {
    const { plain, times } = split(n.props);
    const labels = n.labels.map((l) => ":" + ident(l)).join("");
    add("n" + labels + Object.keys(times).sort(), { k: n.k, p: plain, t: times },
      `UNWIND $rows AS r CREATE (x${labels}) SET x = r.p${sets(times)}, x._k = r.k`);
  }
  for (const g of groups.values()) check(run(db, g.statement, { rows: g.rows }));
  groups.clear();
  for (const e of graph.rels) {
    const { plain, times } = split(e.props);
    add("r" + e.type + Object.keys(times).sort(), { s: e.s, e: e.e, p: plain, t: times },
      `UNWIND $rows AS r MATCH (a {_k: r.s}), (b {_k: r.e}) CREATE (a)-[x:${ident(e.type)}]->(b) SET x = r.p${sets(times)}`);
  }
  for (const g of groups.values()) check(run(db, g.statement, { rows: g.rows }));
}

function check(envelope) {
  if (envelope.error) throw new Error(envelope.error);
  return envelope;
}

function run(db, statement, params) {
  return JSON.parse(db.execute(statement, params ? JSON.stringify(params) : null));
}

self.onmessage = async ({ data }) => {
  const { id, op, db: name } = data;
  try {
    const relate = await ready;
    if (op === "load") {
      stores.get(name)?.free();
      const db = new relate.RelateDb();
      load(db, data.graph);
      stores.set(name, db);
      self.postMessage({ id, envelope: { rows: [] } });
    } else {
      self.postMessage({ id, envelope: run(stores.get(name), data.statement, data.params) });
    }
  } catch (err) {
    self.postMessage({ id, envelope: { error: String(err.message || err), rows: [] } });
  }
};

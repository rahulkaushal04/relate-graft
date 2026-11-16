// Graft merge viewer. merge.json holds every version of each merge; the worker loads each into its own in-memory
// Relate store, and everything drawn here comes back from those stores through Cypher.
const worker = new Worker(new URL("./worker.js", import.meta.url), { type: "module" });
const pending = new Map();
let nextId = 0;
worker.onmessage = ({ data }) => { pending.get(data.id)(data.envelope); pending.delete(data.id); };
const call = (msg) => new Promise((resolve) => { const id = nextId++; pending.set(id, resolve); worker.postMessage({ id, ...msg }); });
const cypher = async (db, statement, params) => {
  const env = await call({ op: "run", db, statement, params });
  if (env.error) throw new Error(env.error);
  return env;
};

const $ = (id) => document.getElementById(id);
const W = 1000, H = 600;
const BANDS = { Entity: 0.12, Fact: 0.5, Episode: 0.88 };
const SIDES = ["base", "ours", "theirs", "merged"];
const stable = (v) => JSON.stringify(v, (k, x) => (x && typeof x === "object" && !Array.isArray(x)
  ? Object.fromEntries(Object.keys(x).sort().map((key) => [key, x[key]])) : x));
const kind = (labels) => labels.find((l) => l in BANDS) || "other";
const short = (s, n = 24) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

let data, state = { s: 0, view: "merged", playing: null };

// ---------------------------------------------------------------- read the stores back with Cypher
async function readGraph(db) {
  const nodes = new Map(), rels = new Map();
  for (const r of (await cypher(db, "MATCH (n) RETURN n._k AS k, labels(n) AS labels, properties(n) AS props")).rows) {
    delete r.props._k;
    nodes.set(r.k, { k: r.k, labels: r.labels, props: r.props });
  }
  const q = "MATCH (a)-[r]->(b) RETURN a._k AS s, type(r) AS type, b._k AS e, properties(r) AS props";
  for (const r of (await cypher(db, q)).rows) rels.set(`${r.type}|${r.s}|${r.e}`, { id: `${r.type}|${r.s}|${r.e}`, ...r });
  return { nodes, rels };
}

const dbName = (s, view) => `${s}:${view}`;
const views = (sc) => [...SIDES, ...sc.conflicts.flatMap((c) => c.choices.map((ch) => `${c.id}:${ch}`))];
const viewTitle = (sc, v) => {
  if (SIDES.includes(v)) return v;
  const [id, ch] = v.split(":");
  return `merged, ${id} → ${ch}`;
};

async function load() {
  data = await (await fetch("merge.json")).json();
  const total = data.scenarios.reduce((n, sc) => n + views(sc).length, 0);
  let done = 0;
  for (const [i, sc] of data.scenarios.entries()) {
    sc.graphs = {};
    for (const v of views(sc)) {
      const graph = SIDES.includes(v) ? sc.versions[v] : sc.conflicts.find((c) => v.startsWith(c.id)).outcomes[v.split(":")[1]].graph;
      const env = await call({ op: "load", db: dbName(i, v), graph });
      if (env.error) throw new Error(env.error);
      sc.graphs[v] = await readGraph(dbName(i, v));
      $("status").textContent = `Loading versions into Relate… ${++done}/${total}`;
    }
    sc.layout = layout(sc);
  }
  const v = await cypher(dbName(0, "base"), "CALL dbms.components() YIELD name, versions WHERE name = 'Relate' RETURN versions[0] AS v");
  $("engine").textContent = `Relate ${v.rows[0].v} · WebAssembly · ${total} stores in your browser`;
  $("status").remove();
}

// ---------------------------------------------------------------- layout: once per merge, shared by every version
function layout(sc) {
  const nodes = new Map(), links = new Map();
  for (const g of Object.values(sc.graphs)) {
    g.nodes.forEach((n, k) => nodes.set(k, n));
    g.rels.forEach((r, id) => links.set(id, r));
  }
  // Facts of one slot share a column (memory model), so a SUPERSEDES chain reads as one line of corrections.
  const slots = [...new Set([...nodes.values()].map((n) => n.props.slot).filter((x) => x != null))].sort();
  const column = (slot) => 90 + (slots.indexOf(slot) + 0.5) * ((W - 180) / slots.length);
  const ns = [...nodes.values()].map((n, i) => ({ id: n.k, band: kind(n.labels), slot: n.props.slot,
    x: n.props.slot != null ? column(n.props.slot) : 60 + (i * 877) % 880, y: H / 2 }));
  for (const slot of slots) {                      // pin each slot's facts in time order, oldest on top
    const chain = ns.filter((d) => d.slot === slot && d.band === "Fact")
      .sort((a, b) => String(nodes.get(a.id).props.recordedAt).localeCompare(String(nodes.get(b.id).props.recordedAt)));
    chain.forEach((d, i) => { d.fx = column(slot); d.fy = H * BANDS.Fact + (i - (chain.length - 1) / 2) * 46; });
  }
  const ls = [...links.values()].map((r) => ({ source: r.s, target: r.e }));
  d3.forceSimulation(ns)
    .force("link", d3.forceLink(ls).id((d) => d.id).distance(90).strength(0.2))
    .force("charge", d3.forceManyBody().strength(-420))
    .force("collide", d3.forceCollide(36))
    .force("x", d3.forceX((d) => (d.slot != null ? column(d.slot) : W / 2)).strength((d) => (d.slot != null ? 0.6 : 0.02)))
    .force("y", d3.forceY((d) => H * (BANDS[d.band] ?? 0.5)).strength(0.9))
    .stop().tick(500);
  return new Map(ns.map((d) => [d.id, { x: Math.max(40, Math.min(W - 40, d.fx ?? d.x)), y: Math.max(30, Math.min(H - 30, d.fy ?? d.y)) }]));
}

// ---------------------------------------------------------------- where each element came from, in a view
function classify(sc, view) {
  const g = sc.graphs, base = g.base, cur = g[view];
  const out = { nodes: new Map(), rels: new Map() };
  const same = (a, b) => a && b && stable(a.props) === stable(b.props);
  const origin = (key, kindOf) => {
    const x = cur[kindOf].get(key), b = base[kindOf].get(key);
    if (view === "base") return "neutral";
    if (view === "ours" || view === "theirs") {
      if (!b) return view;
      return same(x, b) ? "neutral" : `${view} changed`;
    }
    if (same(x, b)) return "neutral";
    if (same(x, g.ours[kindOf].get(key))) return b ? "ours changed" : "ours";
    if (same(x, g.theirs[kindOf].get(key))) return b ? "theirs changed" : "theirs";
    return b ? "graft changed" : "graft";
  };
  cur.nodes.forEach((n, k) => out.nodes.set(k, { ...n, cls: origin(k, "nodes") }));
  cur.rels.forEach((r, id) => out.rels.set(id, { ...r, cls: origin(id, "rels") }));
  base.nodes.forEach((n, k) => { if (!cur.nodes.has(k)) out.nodes.set(k, { ...n, cls: "ghost" }); });
  base.rels.forEach((r, id) => { if (!cur.rels.has(id)) out.rels.set(id, { ...r, cls: "ghost" }); });
  if (view === "merged") {
    for (const c of sc.conflicts) {
      if (c.node && out.nodes.has(c.node)) out.nodes.get(c.node).cls += " conflict";
      if (c.rel) {
        const id = `${c.rel.type}|${c.rel.s}|${c.rel.e}`;
        if (out.rels.has(id)) out.rels.get(id).cls = "conflict";
      }
    }
  }
  return out;
}

// ---------------------------------------------------------------- drawing
const svg = d3.select("#graph").attr("viewBox", `0 0 ${W} ${H}`);
const defs = svg.append("defs");
for (const c of ["neutral", "ours", "theirs", "graft", "ghost", "conflict"]) {
  defs.append("marker").attr("id", `arrow-${c}`).attr("viewBox", "0 -4 8 8").attr("refX", 7).attr("markerWidth", 7)
    .attr("markerHeight", 7).attr("orient", "auto").append("path").attr("d", "M0,-4L8,0L0,4").style("fill", `var(--${c})`);
}
const bandLayer = svg.append("g"), edgeLayer = svg.append("g"), nodeLayer = svg.append("g");
for (const [name, f] of Object.entries(BANDS)) {
  bandLayer.append("text").attr("class", "band").attr("x", 12).attr("y", H * f - 22).text({ Entity: "entities", Fact: "facts", Episode: "episodes" }[name]);
}
const symbol = { Entity: d3.symbolCircle, Fact: d3.symbolSquare, Episode: d3.symbolDiamond, other: d3.symbolCircle };
const size = { Entity: 300, Fact: 190, Episode: 130, other: 170 };
const label = (n) => {
  const p = n.props;
  if (kind(n.labels) === "Entity") return p.name ?? p.key ?? "";
  if (kind(n.labels) === "Fact") return short(String(p.text ?? p.id ?? ""));
  if (kind(n.labels) === "Episode") return String(p.id ?? "");
  return short(String(Object.values(p).find((v) => typeof v === "string") ?? n.labels.join(":")), 18);
};

function edgePath(r, pos) {
  const a = pos.get(r.s), b = pos.get(r.e);
  const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
  const pad = 13, bend = r.type === "SUPERSEDES" ? 0.28 : 0.1;
  const x1 = a.x + (dx / len) * pad, y1 = a.y + (dy / len) * pad, x2 = b.x - (dx / len) * (pad + 2), y2 = b.y - (dy / len) * (pad + 2);
  const mx = (x1 + x2) / 2 - dy * bend, my = (y1 + y2) / 2 + dx * bend;
  return `M${x1},${y1} Q${mx},${my} ${x2},${y2}`;
}

function draw() {
  const sc = data.scenarios[state.s], pos = sc.layout, g = classify(sc, state.view);
  const t = d3.transition().duration(500);
  edgeLayer.selectAll("path.edge").data([...g.rels.values()], (d) => d.id)
    .join(
      (enter) => enter.append("path").attr("opacity", 0).call((e) => e.transition(t).attr("opacity", 1)),
      (update) => update,
      (exit) => exit.transition(t).attr("opacity", 0).remove())
    .attr("class", (d) => `edge ${d.type} ${d.cls.split(" ")[0]}`)
    .attr("d", (d) => edgePath(d, pos))
    .attr("marker-end", (d) => `url(#arrow-${d.cls.split(" ")[0]})`)
    .on("mouseenter", (ev, d) => tip(ev, `<b>${d.type}</b>`, d.props, d.cls))
    .on("mousemove", moveTip).on("mouseleave", hideTip);
  nodeLayer.selectAll("g.node").data([...g.nodes.values()], (d) => d.k)
    .join(
      (enter) => {
        const n = enter.append("g").attr("opacity", 0);
        n.append("circle").attr("class", "ring").attr("r", 17);
        n.append("path").attr("class", "shape");
        n.append("text").attr("text-anchor", "middle");
        n.transition(t).attr("opacity", 1);
        return n;
      },
      (update) => update.call((u) => u.transition(t).attr("opacity", 1)),
      (exit) => exit.transition(t).attr("opacity", 0).remove())
    .attr("class", (d) => `node ${kind(d.labels)} ${d.cls}`)
    .attr("transform", (d) => `translate(${pos.get(d.k).x},${pos.get(d.k).y})`)
    .on("mouseenter", (ev, d) => tip(ev, `<b>:${d.labels.join(":")}</b>`, d.props, d.cls))
    .on("mousemove", moveTip).on("mouseleave", hideTip)
    .call((n) => {
      n.select("path.shape").attr("d", (d) => d3.symbol(symbol[kind(d.labels)], size[kind(d.labels)])());
      n.select("text").attr("y", (d) => (kind(d.labels) === "Episode" ? 20 : 24)).text(label);
    });
}

const describe = (cls) => ({ neutral: "unchanged from base", ours: "added by ours", theirs: "added by theirs",
  graft: "written by the merge", ghost: "removed (in base only)", conflict: "in conflict" })[cls.split(" ")[0]] +
  (cls.includes("changed") ? ", changed" : "") + (cls.includes(" conflict") ? " · in conflict" : "");
function tip(ev, head, props, cls) {
  const rows = Object.entries(props).map(([k, v]) => `${k}: ${short(typeof v === "string" ? v : JSON.stringify(v), 60)}`);
  $("tip").innerHTML = `${head} <span style="color:var(--muted)">${describe(cls)}</span><br>` +
    rows.map((r) => r.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c])).join("<br>");
  $("tip").style.opacity = 1;
  moveTip(ev);
}
function moveTip(ev) {
  const t = $("tip"), x = Math.min(ev.clientX + 14, innerWidth - t.offsetWidth - 8);
  t.style.left = `${x}px`; t.style.top = `${Math.min(ev.clientY + 14, innerHeight - t.offsetHeight - 8)}px`;
}
function hideTip() { $("tip").style.opacity = 0; }

// ---------------------------------------------------------------- side panels
function setView(view) {
  state.view = view;
  document.querySelectorAll("#versions button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === view)));
  document.querySelectorAll(".choice").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === view)));
  $("db").value = view;
  draw();
  runQuery();
}

function nodeName(sc, k) {
  const n = sc.graphs.base.nodes.get(k) || sc.graphs.merged.nodes.get(k);
  return n ? `:${kind(n.labels)} ${label(n)}` : k;
}

function renderSide() {
  const sc = data.scenarios[state.s];
  $("story").textContent = sc.story;
  $("versions").replaceChildren(...SIDES.map((v) => {
    const b = document.createElement("button");
    b.type = "button"; b.dataset.v = v; b.textContent = v[0].toUpperCase() + v.slice(1);
    b.onclick = () => { stop(); setView(v); };
    return b;
  }));
  const box = $("conflicts");
  box.replaceChildren();
  if (!sc.conflicts.length) box.innerHTML = `<p class="empty">None: Graft merged everything. ${sc.model === "memory" ? "Concurrent corrections were ordered in time." : ""}</p>`;
  for (const c of sc.conflicts) {
    const el = document.createElement("div");
    el.className = "conflict";
    const k = c.node || c.rel?.s;
    const val = (side) => {
      const n = sc.graphs[side].nodes.get(c.node);
      const v = n ? (c.detail ? n.props[c.detail] : n.props) : undefined;
      return v === undefined ? "—" : typeof v === "string" ? `"${v}"` : JSON.stringify(v);
    };
    el.innerHTML = `<div class="what">${c.kind} on ${nodeName(sc, k)}${c.detail ? ` .${c.detail}` : ""}</div>
      <div class="id">conflict ${c.id}</div>
      <div class="vals"><span class="k">base</span><span>${val("base")}</span>
      <span class="k">ours</span><span class="ours">${val("ours")}</span>
      <span class="k">theirs</span><span class="theirs">${val("theirs")}</span></div>`;
    const choices = document.createElement("div");
    choices.className = "choices";
    for (const ch of c.choices) {
      const b = document.createElement("button");
      b.className = "choice"; b.type = "button"; b.dataset.v = `${c.id}:${ch}`;
      b.textContent = `graft_resolve → ${ch}`;
      b.onclick = () => { stop(); setView(b.dataset.v); };
      choices.append(b);
    }
    el.append(choices);
    box.append(el);
  }
  $("notes").replaceChildren(...(sc.notes.length ? sc.notes : [["none"]]).map((n) => {
    const li = document.createElement("li"); li.textContent = n.join(" "); return li;
  }));
  $("db").replaceChildren(...views(sc).map((v) => new Option(viewTitle(sc, v), v)));
  const samples = sc.model === "memory" ? MEMORY_SAMPLES : GENERIC_SAMPLES;
  $("samples").replaceChildren(...samples.map(([name, q]) => {
    const b = document.createElement("button");
    b.className = "chip"; b.type = "button"; b.textContent = name;
    b.onclick = () => { $("cypher").value = q; runQuery(); };
    return b;
  }));
  $("cypher").value = samples[0][1];
}

const MEMORY_SAMPLES = [
  ["current facts", "MATCH (f:Fact) WHERE f.closedAt IS NULL\nRETURN f.slot AS slot, f.text AS current\nORDER BY slot"],
  ["correction chains", "MATCH p = (f:Fact)-[:SUPERSEDES*]->(old:Fact)\nWHERE f.closedAt IS NULL AND NOT (old)-[:SUPERSEDES]->()\nRETURN f.slot AS slot, [n IN nodes(p) | n.text] AS newest_first"],
  ["invariant: one current fact per slot", "MATCH (f:Fact) WHERE f.closedAt IS NULL\nWITH f.slot AS slot, count(*) AS current WHERE current > 1\nRETURN slot, current"],
  ["provenance", "MATCH (f:Fact)-[:FROM]->(e:Episode)\nRETURN f.text AS fact, e.session AS session, e.at AS at\nORDER BY at"],
];
const GENERIC_SAMPLES = [
  ["labels", "MATCH (n) UNWIND labels(n) AS label\nRETURN label, count(*) AS nodes ORDER BY nodes DESC"],
  ["relationship types", "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY n DESC"],
];

async function runQuery() {
  const out = $("result");
  try {
    const t0 = performance.now();
    const env = await cypher(dbName(state.s, $("db").value), $("cypher").value);
    const ms = (performance.now() - t0).toFixed(1);
    const cell = (v) => (typeof v === "string" ? v : JSON.stringify(v));
    const table = document.createElement("table");
    table.innerHTML = `<thead><tr>${env.columns.map((c) => `<th></th>`).join("")}</tr></thead><tbody></tbody>`;
    table.querySelectorAll("th").forEach((th, i) => { th.textContent = env.columns[i]; });
    for (const row of env.rows) {
      const tr = table.tBodies[0].insertRow();
      for (const c of env.columns) tr.insertCell().textContent = cell(row[c]);
    }
    const meta = document.createElement("div");
    meta.className = "meta";
    meta.textContent = `${env.rows.length} row${env.rows.length === 1 ? "" : "s"} · ${ms} ms · ${viewTitle(data.scenarios[state.s], $("db").value)}`;
    out.replaceChildren(table, meta);
  } catch (err) {
    const e = document.createElement("div");
    e.className = "err"; e.textContent = err.message;
    out.replaceChildren(e);
  }
}

// ---------------------------------------------------------------- play: base → ours → theirs → merged
function stop() { clearTimeout(state.playing); state.playing = null; $("play").textContent = "▶ Play merge"; }
function play() {
  if (state.playing) return stop();
  $("play").textContent = "■ Stop";
  const step = (i) => {
    setView(SIDES[i]);
    state.playing = i < SIDES.length - 1 ? setTimeout(() => step(i + 1), 1700) : null;
    if (!state.playing) $("play").textContent = "▶ Play merge";
  };
  step(0);
}

function selectScenario(i) {
  stop();
  state.s = i;
  document.querySelectorAll("#scenarios button").forEach((b, j) => b.setAttribute("aria-selected", String(i === j)));
  renderSide();
  nodeLayer.selectAll("*").remove();
  edgeLayer.selectAll("*").remove();
  setView("merged");
}

$("play").onclick = play;
$("run").onclick = runQuery;
$("db").onchange = runQuery;
$("cypher").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); runQuery(); } });

load().then(() => {
  $("scenarios").replaceChildren(...data.scenarios.map((sc, i) => {
    const b = document.createElement("button");
    b.type = "button"; b.role = "tab"; b.textContent = sc.title;
    b.onclick = () => selectScenario(i);
    return b;
  }));
  selectScenario(Math.min(Number(location.hash.slice(1)) || 0, data.scenarios.length - 1));   // #1 links to the second merge
}).catch((err) => { $("status").textContent = `Could not load: ${err.message}`; console.error(err); });

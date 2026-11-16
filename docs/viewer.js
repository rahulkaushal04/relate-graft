// Graft merge viewer. merge.json holds every version of each merge; the worker loads each into its own in-memory
// Relate store, and everything on the screen comes back from those stores through Cypher.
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
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) k === "class" ? (e.className = v) : k.startsWith("on") ? (e[k] = v) : e.setAttribute(k, v);
  e.append(...kids.filter((k) => k != null));
  return e;
};
const W = 1000;
let H = 560;                                       // set from the card's shape, so the drawing fills it
const BANDS = { Entity: 0.12, Fact: 0.5, Episode: 0.88 };
const SIDES = ["base", "ours", "theirs", "merged"];
const SIDE_NAME = { base: "Base", ours: "Ours", theirs: "Theirs", merged: "Merged" };
const SIDE_COLOR = { base: "var(--neutral)", ours: "var(--ours)", theirs: "var(--theirs)", merged: "var(--graft)" };
const stable = (v) => JSON.stringify(v, (k, x) => (x && typeof x === "object" && !Array.isArray(x)
  ? Object.fromEntries(Object.keys(x).sort().map((key) => [key, x[key]])) : x));
const kind = (labels) => labels.find((l) => l in BANDS) || "other";
const short = (s, n = 24) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const plural = (n, word) => `${n.toLocaleString("en")} ${word}${n === 1 ? "" : "s"}`;
const signed = (n) => (n > 0 ? `+${n}` : n < 0 ? `−${-n}` : "0");

let data, state = { s: 0, view: "merged", playing: null, ready: false };

// ---------------------------------------------------------------- read the stores back with Cypher
async function readGraph(db) {
  const nodes = new Map(), rels = new Map(), groups = new Map();
  for (const r of (await cypher(db, "MATCH (n) RETURN n._k AS k, labels(n) AS labels, properties(n) AS props")).rows) {
    delete r.props._k;
    nodes.set(r.k, { k: r.k, labels: r.labels, props: r.props });
  }
  const q = "MATCH (a)-[r]->(b) RETURN a._k AS s, type(r) AS type, b._k AS e, properties(r) AS props";
  for (const r of (await cypher(db, q)).rows) {
    const id = `${r.type}|${r.s}|${r.e}`;
    groups.set(id, [...(groups.get(id) || []), r]);
  }
  for (const [id, group] of groups) {              // parallel relationships keep their own identity, as in Graft
    const seen = new Map();
    for (const r of group) {
      const p = stable(r.props), n = seen.get(p) ?? 0;
      seen.set(p, n + 1);
      const key = group.length === 1 ? id : `${id}|${p}#${n}`;
      rels.set(key, { id: key, ...r });
    }
  }
  return { nodes, rels };
}

const dbName = (s, view) => `${s}:${view}`;
const views = (sc) => [...SIDES, ...sc.conflicts.flatMap((c) => c.choices.map((ch) => `${c.id}:${ch}`))];
const viewTitle = (v) => (SIDES.includes(v) ? SIDE_NAME[v] : `Merged, ${v.split(":")[0]} → ${v.split(":")[1]}`);

async function load() {
  const res = await fetch("merge.json");
  if (!res.ok) throw new Error("merge.json is missing next to this page. Regenerate the viewer with make view, or graft view -o DIR.");
  data = await res.json();
  const total = data.scenarios.reduce((n, sc) => n + views(sc).length, 0);
  for (const [i, sc] of data.scenarios.entries()) {
    sc.graphs = {};
    for (const v of views(sc)) {
      const graph = SIDES.includes(v) ? sc.versions[v] : sc.conflicts.find((c) => v.startsWith(c.id)).outcomes[v.split(":")[1]].graph;
      const env = await call({ op: "load", db: dbName(i, v), graph });
      if (env.error) throw new Error(env.error);
      sc.graphs[v] = await readGraph(dbName(i, v));
    }
  }
  const v = await cypher(dbName(0, "base"), "CALL dbms.components() YIELD name, versions WHERE name = 'Relate' RETURN versions[0] AS v");
  $("engine").textContent = `Relate ${v.rows[0].v}, WebAssembly. ${plural(total, "store")} in this tab.`;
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
    chain.forEach((d, i) => { d.fx = column(slot); d.fy = H * BANDS.Fact + (i - (chain.length - 1) / 2) * 44; });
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
    if (view === "ours" || view === "theirs") return !b ? view : same(x, b) ? "neutral" : `${view} changed`;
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
      for (const k of [c.node, c.other]) if (k && out.nodes.has(k)) out.nodes.get(k).cls += " conflict";
      if (c.rel) {
        const id = `${c.rel.type}|${c.rel.s}|${c.rel.e}`;
        if (out.rels.has(id)) out.rels.get(id).cls = "conflict";
      }
    }
  }
  return out;
}

// ---------------------------------------------------------------- the graph
const svg = d3.select("#graph").attr("viewBox", `0 0 ${W} ${H}`);
const defs = svg.append("defs");
for (const c of ["neutral", "ours", "theirs", "graft", "ghost", "conflict"]) {
  defs.append("marker").attr("id", `arrow-${c}`).attr("viewBox", "0 -4 8 8").attr("refX", 7).attr("markerWidth", 7)
    .attr("markerHeight", 7).attr("orient", "auto").append("path").attr("d", "M0,-4L8,0L0,4").style("fill", `var(--${c})`);
}
const bandLayer = svg.append("g"), edgeLayer = svg.append("g"), nodeLayer = svg.append("g");
const symbol = { Entity: d3.symbolCircle, Fact: d3.symbolSquare, Episode: d3.symbolDiamond, other: d3.symbolCircle };
const size = { Entity: 280, Fact: 180, Episode: 130, other: 170 };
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
  bandLayer.selectAll("text").data(sc.model === "memory" ? Object.entries(BANDS) : [])
    .join("text").attr("class", "band").attr("x", 12).attr("y", ([, f]) => H * f - 24)
    .text(([name]) => ({ Entity: "Entities", Fact: "Facts", Episode: "Episodes" })[name]);
  edgeLayer.selectAll("path.edge").data([...g.rels.values()], (d) => d.id)
    .join("path")
    .attr("class", (d) => `edge ${d.type} ${d.cls.split(" ")[0]}`)
    .attr("d", (d) => edgePath(d, pos))
    .attr("marker-end", (d) => `url(#arrow-${d.cls.split(" ")[0]})`)
    .on("mouseenter", (ev, d) => tip(ev, d.type, d.props, d.cls))
    .on("mousemove", moveTip).on("mouseleave", hideTip);
  nodeLayer.selectAll("g.node").data([...g.nodes.values()], (d) => d.k)
    .join((enter) => {
      const n = enter.append("g");
      n.append("circle").attr("class", "ring").attr("r", 17);
      n.append("path").attr("class", "shape");
      n.append("text").attr("text-anchor", "middle");
      return n;
    })
    .attr("class", (d) => `node ${kind(d.labels)} ${d.cls}`)
    .attr("transform", (d) => `translate(${pos.get(d.k).x},${pos.get(d.k).y})`)
    .on("mouseenter", (ev, d) => tip(ev, `:${d.labels.join(":")}`, d.props, d.cls))
    .on("mousemove", moveTip).on("mouseleave", hideTip)
    .call((n) => {
      n.select("path.shape").attr("d", (d) => d3.symbol(symbol[kind(d.labels)], size[kind(d.labels)])());
      n.select("text").attr("y", (d) => (kind(d.labels) === "Episode" ? 20 : 25)).text(label);
    });
}

const describe = (cls) => ({ neutral: "unchanged from base", ours: "from ours", theirs: "from theirs",
  graft: "written by the merge", ghost: "in base only, removed", conflict: "in conflict" })[cls.split(" ")[0]] +
  (cls.includes("changed") ? ", changed" : "") + (cls.includes(" conflict") ? ", in conflict" : "");
function tip(ev, head, props, cls) {
  const t = $("tip");
  t.replaceChildren(el("b", {}, head), ` ${describe(cls)}`,
    ...Object.entries(props).flatMap(([k, v]) => [el("br"), el("span", { class: "k" }, `${k} `),
      short(typeof v === "string" ? v : JSON.stringify(v), 60)]));
  t.style.opacity = 1;
  moveTip(ev);
}
function moveTip(ev) {
  const t = $("tip");
  t.style.left = `${Math.min(ev.clientX + 14, innerWidth - t.offsetWidth - 8)}px`;
  t.style.top = `${Math.min(ev.clientY + 14, innerHeight - t.offsetHeight - 8)}px`;
}
function hideTip() { $("tip").style.opacity = 0; }

const LEGEND = [["ours", "From ours"], ["theirs", "From theirs"], ["graft", "Written by the merge"], ["ghost", "Removed", "3 3"], ["conflict", "Conflict"]];
function renderLegend() {
  $("legend").replaceChildren(...LEGEND.map(([c, text, dash]) => {
    const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    s.setAttribute("viewBox", "0 0 18 8");
    s.innerHTML = `<line x1="1" y1="4" x2="17" y2="4" stroke="var(--${c})" stroke-width="2.4" ${dash ? `stroke-dasharray="${dash}"` : ""}/>`;
    return el("span", {}, s, text);
  }));
}

// ---------------------------------------------------------------- figures and words, all from the stores
const counts = (g) => ({ nodes: g.nodes.size, rels: g.rels.size });
const nodeName = (sc, k) => {
  const n = sc.graphs.base.nodes.get(k) || sc.graphs.merged.nodes.get(k) || sc.graphs.ours.nodes.get(k);
  return n ? `${kind(n.labels) === "other" ? n.labels[0] : kind(n.labels)} ${label(n)}` : k;
};
const valueOf = (sc, side, c) => {
  if (c.kind === "same question") {                 // two facts: ours's is c.other, theirs's is c.node
    const n = side === "base" ? null : sc.graphs[side].nodes.get(side === "ours" ? c.other : c.node);
    return n ? `“${String(n.props.text).replace(/\.$/, "")}”` : "—";
  }
  const n = sc.graphs[side].nodes.get(c.node);
  const v = n ? (c.detail ? n.props[c.detail] : n.props) : undefined;
  return v === undefined ? "—" : typeof v === "string" ? `“${v}”` : JSON.stringify(v);
};
const slotOf = (sc, side, k) => sc.graphs[side].nodes.get(k)?.props.slot ?? "—";
const CHOICE = { ours: "Keep ours", theirs: "Keep theirs", keep: "Keep", drop: "Drop",
  same: "Same question", different: "Different questions" };
const revName = (sc, side) => sc.revs?.[side]?.branch || SIDE_NAME[side].toLowerCase();

function renderTop() {
  const sc = data.scenarios[state.s], r = sc.revs || {};
  const rev = (side) => el("span", { class: "rev" }, el("i", { style: `background:${SIDE_COLOR[side]}` }),
    el("b", {}, revName(sc, side)), " ", r[side] ? el("span", { class: "mono" }, r[side].sha) : null);
  const parts = [el("span", {}, "Merging"), rev("theirs"), el("span", {}, "into"), rev("ours"), el("span", {}, "from base"), rev("base")];
  $("top").replaceChildren(...parts.flatMap((p, i) => (i ? [" ", p] : [p])));   // spaces: read as words, not one string
  $("scope").textContent = `${sc.store}/, a Relate store`;
}

function renderTitle() {
  const sc = data.scenarios[state.s], merged = counts(sc.graphs.merged), base = counts(sc.graphs.base);
  const n = sc.conflicts.length;
  $("title").textContent = sc.title;
  $("status").replaceChildren(el("span", { class: `pill ${n ? "bad" : "ok"}` }, n ? plural(n, "conflict") : "Ready to commit"));
  const chains = sc.chains;
  if (n) {
    const c = sc.conflicts[0];
    if (c.kind === "same question") {
      $("finding").replaceChildren(`Not merged. ${revName(sc, "ours")} and ${revName(sc, "theirs")} each answered `,
        el("b", {}, "the same question under a different slot"), `: ${valueOf(sc, "ours", c)} and ${valueOf(sc, "theirs", c)}.`
        + " Relate's vector search found them. Say whether they are one question.");
      $("story").textContent = sc.story;
      return;
    }
    const what = c.detail ? `the ${c.detail} of ${nodeName(sc, c.node || c.rel?.s)}` : nodeName(sc, c.node || c.rel?.s);
    $("finding").replaceChildren(`Not merged. ${revName(sc, "ours")} and ${revName(sc, "theirs")} disagree on `, el("b", {}, what),
      `: ${valueOf(sc, "ours", c)} against ${valueOf(sc, "theirs", c)}. Keep one to see the merge it makes.`);
  } else {
    $("finding").replaceChildren("Merged with no conflicts: ",
      el("b", {}, `${signed(merged.nodes - base.nodes)} nodes, ${signed(merged.rels - base.rels)} relationships`),
      chains ? ` against base, and ${plural(chains, "correction chain")} rebuilt in time order.` : " against base.");
  }
  $("story").textContent = sc.story;
}

function renderVersions() {
  const sc = data.scenarios[state.s], base = counts(sc.graphs.base);
  $("versions").replaceChildren(...SIDES.map((side) => {
    const c = counts(sc.graphs[side]);
    const sub = side === "base" ? `${plural(c.rels, "relationship")}`
      : `${signed(c.nodes - base.nodes)} nodes, ${signed(c.rels - base.rels)} relationships vs base`;
    return el("button", { type: "button", role: "tab", "data-v": side, "aria-selected": "false",
      onclick: () => { stop(); setView(side); } },
      el("span", { class: "v-label" }, el("i", { style: `background:${SIDE_COLOR[side]}` }),
        SIDE_NAME[side], sc.revs?.[side]?.branch && side !== "merged" ? el("span", { class: "muted", style: "font-weight:400" }, sc.revs[side].branch) : null),
      el("div", { class: "v-value num" }, String(c.nodes), el("small", {}, "nodes")),
      el("div", { class: "v-sub num" }, sub));
  }));
}

function renderConflicts() {
  const sc = data.scenarios[state.s], box = $("conflicts");
  $("conflict-count").textContent = sc.conflicts.length ? `${sc.conflicts.length} open` : "";
  if (!sc.conflicts.length) {
    box.replaceChildren(el("p", { class: "empty" }, "None. Every change from both branches merged without a decision."));
    return;
  }
  box.replaceChildren(...sc.conflicts.map((c) => {
    const kv = el("dl", { class: "kv" }, ...["base", "ours", "theirs"].flatMap((side) => [
      el("dt", {}, el("i", { style: `background:${SIDE_COLOR[side]}` }), side), el("dd", {}, valueOf(sc, side, c))]));
    const cmd = el("p", { class: "cmd", id: `cmd-${c.id}`, hidden: "" });
    const choices = el("div", { class: "choices" }, ...c.choices.map((ch) => el("button", {
      class: "btn choice", type: "button", "data-v": `${c.id}:${ch}`, "aria-pressed": "false",
      onclick: () => { stop(); setView(`${c.id}:${ch}`); } }, CHOICE[ch] || ch)));
    return el("div", { class: "conflict" },
      el("div", { class: "c-what" }, c.kind === "same question"
        ? `Same question in two slots: ${slotOf(sc, "ours", c.other)} and ${slotOf(sc, "theirs", c.node)}`
        : `${c.kind[0].toUpperCase()}${c.kind.slice(1)} on ${nodeName(sc, c.node || c.rel?.s)}${c.detail ? `, ${c.detail}` : ""}`),
      el("div", { class: "c-id mono" }, c.id), kv, choices, cmd);
  }));
}

async function renderInvariants() {
  const sc = data.scenarios[state.s], box = $("invariants"), view = state.view;
  const names = Object.keys(sc.invariants || {});
  $("inv-scope").textContent = names.length ? `on ${viewTitle(view).toLowerCase()}` : "";
  if (!names.length) {
    box.replaceChildren(el("p", { class: "empty" }, "This model declares none; Graft checks structure only."));
    return;
  }
  const rows = await Promise.all(names.map(async (name) => {
    try { return [name, (await cypher(dbName(state.s, view), sc.invariants[name])).rows[0].bad]; }
    catch { return [name, null]; }
  }));
  if (view !== state.view) return;
  box.replaceChildren(el("table", {},
    el("thead", {}, el("tr", {}, el("th", {}, "Rule, run as Cypher"), el("th", { class: "num" }, "Violations"))),
    el("tbody", {}, ...rows.map(([name, bad]) => el("tr", {}, el("td", {}, name[0].toUpperCase() + name.slice(1)),
      el("td", { class: `num ${bad ? "bad-count" : "zero"}` }, bad == null ? "—" : String(bad)))))));
}

function renderChanges() {
  const sc = data.scenarios[state.s], g = classify(sc, "merged");
  const tally = (origin) => ["nodes", "rels"].map((k) => [...g[k].values()].filter((x) => x.cls.split(" ")[0] === origin).length);
  const rows = [["ours", `From ${revName(sc, "ours")}`], ["theirs", `From ${revName(sc, "theirs")}`],
    ["graft", "Written by the merge"], ["ghost", "Removed"]];
  const fig = (n) => el("td", { class: `num ${n ? "" : "zero"}` }, String(n));
  const notes = sc.notes;
  $("changes").replaceChildren(
    el("table", {},
      el("thead", {}, el("tr", {}, el("th", {}, "Origin"), el("th", { class: "num" }, "Nodes"), el("th", { class: "num" }, "Relationships"))),
      el("tbody", {}, ...rows.map(([origin, name]) => {
        const [nodes, rels] = tally(origin);
        return el("tr", {}, el("td", {}, el("span", { class: "dot", style: `background:var(--${origin})` }), name), fig(nodes), fig(rels));
      }))),
    notes.length ? el("ul", { class: "notes" }, ...notes.map((t) => el("li", {}, t))) : null);
}

// ---------------------------------------------------------------- console
const MEMORY_SAMPLES = [
  ["Current facts", "MATCH (f:Fact) WHERE f.closedAt IS NULL\nRETURN f.slot AS slot, f.text AS current\nORDER BY slot"],
  ["Correction chains", "MATCH p = (f:Fact)-[:SUPERSEDES*]->(old:Fact)\nWHERE f.closedAt IS NULL AND NOT (old)-[:SUPERSEDES]->()\nRETURN f.slot AS slot, [n IN nodes(p) | n.text] AS newest_first"],
  ["Provenance", "MATCH (f:Fact)-[:FROM]->(e:Episode)\nRETURN f.text AS fact, e.session AS session, e.at AS at\nORDER BY at"],
];
const GENERIC_SAMPLES = [
  ["Labels", "MATCH (n) UNWIND labels(n) AS label\nRETURN label, count(*) AS nodes ORDER BY nodes DESC"],
  ["Relationship types", "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY n DESC"],
];
function renderConsole() {
  const sc = data.scenarios[state.s];
  $("db").replaceChildren(...views(sc).map((v) => new Option(viewTitle(v), v)));
  const samples = sc.model === "memory" ? MEMORY_SAMPLES : GENERIC_SAMPLES;
  $("samples").replaceChildren(...samples.map(([name, q]) => el("button", { type: "button", onclick: () => { $("cypher").value = q; runQuery(); } }, name)));
  $("cypher").value = samples[0][1];
}

async function runQuery() {
  const out = $("result");
  try {
    const t0 = performance.now();
    const env = await cypher(dbName(state.s, $("db").value), $("cypher").value);
    const ms = (performance.now() - t0).toFixed(1);
    const cell = (v) => (v == null ? "—" : typeof v === "string" ? v : JSON.stringify(v));
    out.replaceChildren(
      el("table", {}, el("thead", {}, el("tr", {}, ...env.columns.map((c) => el("th", {}, c)))),
        el("tbody", {}, ...env.rows.map((row) => el("tr", {}, ...env.columns.map((c) => el("td", {}, cell(row[c]))))))),
      el("div", { class: "meta num" }, `${plural(env.rows.length, "row")} in ${ms} ms, on ${viewTitle($("db").value).toLowerCase()}`));
  } catch (err) {
    out.replaceChildren(el("div", { class: "err" }, err.message));
  }
}

// ---------------------------------------------------------------- state
function setView(view) {
  state.view = view;
  const sc = data.scenarios[state.s];
  document.querySelectorAll("#versions button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.v === view)));
  document.querySelectorAll(".choice").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.v === view)));
  for (const c of sc.conflicts) {
    const cmd = $(`cmd-${c.id}`), [id, ch] = view.split(":");
    cmd.hidden = id !== c.id;
    if (id === c.id) cmd.textContent = `graft resolve ${sc.store} --choose ${c.id}=${ch}`;
  }
  const preview = !SIDES.includes(view);
  $("preview").hidden = !preview;
  if (preview) {
    const out = sc.conflicts.find((c) => view.startsWith(c.id)).outcomes[view.split(":")[1]];
    $("preview").textContent = `The merge with ${view.split(":")[0]} kept as ${view.split(":")[1]}: `
      + (out.open.length ? `${plural(out.open.length, "conflict")} still open.` : "no conflicts left. The command beside it records this choice.");
  }
  $("db").value = view;
  draw();
  renderInvariants();
  runQuery();
}

function stop() { clearTimeout(state.playing); state.playing = null; $("play").textContent = "Play merge"; }
function play() {
  if (state.playing) return stop();
  $("play").textContent = "Stop";
  const step = (i) => {
    setView(SIDES[i]);
    state.playing = i < SIDES.length - 1 ? setTimeout(() => step(i + 1), 1600) : null;
    if (!state.playing) $("play").textContent = "Play merge";
  };
  step(0);
}

function fitHeight() {
  const box = $("graph").getBoundingClientRect();
  const h = box.width > 0 ? Math.round(Math.max(480, Math.min(900, (W * box.height) / box.width))) : 560;
  if (Math.abs(h - H) < 12) return false;
  H = h;
  svg.attr("viewBox", `0 0 ${W} ${H}`);
  return true;
}

function selectScenario(i) {
  stop();
  state.s = i;
  document.querySelectorAll("#merges button").forEach((b, j) => (i === j ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  nodeLayer.selectAll("*").remove();
  edgeLayer.selectAll("*").remove();
  renderTop(); renderTitle(); renderVersions(); renderConflicts(); renderChanges(); renderConsole();
  const sc = data.scenarios[i];
  if (fitHeight() || sc.layoutH !== H) { sc.layout = layout(sc); sc.layoutH = H; }
  setView("merged");
}

let resizing;
new ResizeObserver(() => {
  clearTimeout(resizing);
  resizing = setTimeout(() => {
    if (!state.ready || !fitHeight()) return;          // lay out only once every version has loaded
    const sc = data.scenarios[state.s];
    sc.layout = layout(sc); sc.layoutH = H;
    draw();
  }, 150);
}).observe($("graph"));

$("play").onclick = play;
$("run").onclick = runQuery;
$("db").onchange = runQuery;
$("cypher").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); runQuery(); } });
renderLegend();

load().then(() => {
  $("merges").replaceChildren(...data.scenarios.map((sc, i) => el("button", { type: "button", onclick: () => { location.hash = String(i); selectScenario(i); } },
    el("span", { class: "label" }, sc.title), sc.conflicts.length ? " " : null,
    sc.conflicts.length ? el("span", { class: "count num", title: plural(sc.conflicts.length, "open conflict"),
      "aria-label": plural(sc.conflicts.length, "open conflict") }, String(sc.conflicts.length)) : null)));
  state.ready = true;
  selectScenario(Math.min(Number(location.hash.slice(1)) || 0, data.scenarios.length - 1));   // #1 opens the second merge
}).catch((err) => {
  const engine = /relate\.js|relate_bg|dynamically imported module/.test(err.message);
  $("title").textContent = "Could not load the merge";
  $("finding").textContent = engine
    ? "Could not download Relate's WebAssembly build from cdn.jsdelivr.net. The viewer needs a network connection."
    : err.message;
  console.error(err);
});

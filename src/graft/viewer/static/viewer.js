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
  e.append(...kids.flat().filter((k) => k != null));
  return e;
};
const SIDES = ["base", "ours", "theirs", "merged"];
const stable = (v) => JSON.stringify(v, (k, x) => (x && typeof x === "object" && !Array.isArray(x)
  ? Object.fromEntries(Object.keys(x).sort().map((key) => [key, x[key]])) : x));
const BANDS = { Entity: 0.14, Fact: 0.5, Episode: 0.86 };
const kind = (labels) => labels.find((l) => l in BANDS) || "other";
const short = (s, n = 24) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const plural = (n, word) => `${n.toLocaleString("en")} ${word}${n === 1 ? "" : "s"}`;
const when = (v) => {
  const d = new Date(typeof v === "string" ? v : v?.$datetime ?? "");
  return isNaN(d) ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
};
const time = (v) => String(typeof v === "string" ? v : v?.$datetime ?? "");

let data, state = { s: 0, view: "merged", graphView: "merged", ready: false };
const dbName = (s, view) => `${s}:${view}`;
const views = (sc) => [...SIDES, ...sc.conflicts.flatMap((c) => c.choices.map((ch) => `${c.id}:${ch}`))];
const who = (sc, side) => sc.revs?.[side]?.branch || { base: "the base", ours: "ours", theirs: "theirs", merged: "the merge" }[side];
const tag = (sc, side) => el("span", { class: `who c-${side}` }, who(sc, side));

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

async function load() {
  const res = await fetch("merge.json");
  if (!res.ok) throw new Error("merge.json is missing next to this page. Regenerate it with make docs, or graft view -o DIR.");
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
  $("engine").textContent = `Relate ${v.rows[0].v} running in this tab (WebAssembly), ${plural(total, "store")}`;
}

// ---------------------------------------------------------------- what changed, in words
const label = (n) => {
  const p = n.props;
  if (kind(n.labels) === "Entity") return p.name ?? p.key ?? "";
  if (kind(n.labels) === "Fact") return String(p.text ?? p.id ?? "");
  if (kind(n.labels) === "Episode") return String(p.id ?? "");
  return String(Object.values(p).find((v) => typeof v === "string") ?? n.labels.join(":"));
};
const isFact = (n) => kind(n.labels) === "Fact";
const memory = (sc) => sc.model === "memory";

// What one branch wrote since the base: for memory, its new facts in time order; otherwise its added or changed nodes.
function learned(sc, side) {
  const g = sc.graphs[side], base = sc.graphs.base, out = [];
  for (const [k, n] of g.nodes) {
    const b = base.nodes.get(k);
    if (memory(sc)) {
      if (isFact(n) && !b) out.push({ text: label(n), at: time(n.props.recordedAt), date: when(n.props.recordedAt) });
    } else if (!b || stable(b.props) !== stable(n.props)) {
      out.push({ text: `${n.labels[0] ?? "Node"} ${label(n)} ${b ? "changed" : "added"}`, at: "", date: "" });
    }
  }
  if (!memory(sc)) for (const [k, n] of base.nodes) if (!g.nodes.has(k)) out.push({ text: `${n.labels[0] ?? "Node"} ${label(n)} deleted`, at: "", date: "" });
  return out.sort((a, b) => a.at.localeCompare(b.at));
}

// Each question (slot) in a version, as the chain of answers that SUPERSEDES links: oldest first, current last.
function chains(sc, view) {
  const g = sc.graphs[view], older = new Map(), newer = new Set();
  for (const r of g.rels.values()) if (r.type === "SUPERSEDES") { older.set(r.s, r.e); newer.add(r.e); }
  const heads = [...g.nodes.values()].filter((n) => isFact(n) && !newer.has(n.k));
  const rows = heads.map((head) => {
    const chain = [head];
    for (let k = older.get(head.k); k && chain.length < 50; k = older.get(k)) chain.push(g.nodes.get(k));
    return { slot: head.props.slot, chain: chain.reverse() };
  });
  const bySlot = rows.reduce((m, r) => m.set(r.slot, (m.get(r.slot) || 0) + (r.chain.at(-1).props.closedAt == null ? 1 : 0)), new Map());
  for (const r of rows) r.problem = bySlot.get(r.slot) > 1;
  return rows.sort((a, b) => String(a.slot).localeCompare(String(b.slot)));
}

const origin = (sc, k) => (sc.graphs.base.nodes.has(k) ? "base" : sc.graphs.ours.nodes.has(k) ? "ours" : sc.graphs.theirs.nodes.has(k) ? "theirs" : "graft");

// ---------------------------------------------------------------- the page, top to bottom
function renderTabs() {
  $("tabs").replaceChildren(...data.scenarios.map((sc, i) => el("button", { type: "button", title: sc.title,
    onclick: () => { location.hash = String(i); selectScenario(i); } }, `Scenario ${i + 1}`)));
}

function renderIntro() {
  const sc = data.scenarios[state.s];
  $("title").textContent = sc.title;
  $("story").textContent = sc.story || "Two branches changed the same Relate store. Here is what each did, and how they merge.";
  const r = sc.revs || {};
  $("branches").replaceChildren(...(r.base ? ["Both branches started from ", el("b", {}, who(sc, "base")),
    ` (${r.base.sha}). We are merging `, tag(sc, "theirs"), " into ", tag(sc, "ours"), "."] : []));
}

function renderLearned() {
  const sc = data.scenarios[state.s];
  $("learned-sec").hidden = false;
  $("learned-h").textContent = memory(sc) ? "What each agent learned, on its own branch" : "What each branch changed";
  $("learned").replaceChildren(...["ours", "theirs"].map((side) => {
    const items = learned(sc, side);
    return el("div", { class: `agent c-${side}` },
      el("h3", {}, tag(sc, side), el("span", { class: "muted" }, plural(items.length, memory(sc) ? "new fact" : "change"))),
      items.length ? el("ul", { class: "learned" }, items.map((x) => el("li", {}, el("span", { class: "when" }, x.date), el("span", {}, x.text))))
        : el("p", { class: "empty" }, "Nothing."));
  }));
}

function renderVersus() {
  const sc = data.scenarios[state.s], theirs = who(sc, "theirs"), ours = who(sc, "ours");
  $("merge-sec").hidden = false;
  const files = sc.files?.length ? sc.files : [sc.store];
  $("git-out").replaceChildren(`$ git merge ${theirs}\n`, ...files.flatMap((f) => [
    `warning: Cannot merge binary files: ${f} (HEAD vs. ${theirs})\n`, el("span", { class: "err" }, `CONFLICT (content): Merge conflict in ${f}\n`)]),
    "Automatic merge failed; fix conflicts and then commit the result.");
  $("without-verdict").textContent = "git stops. It can't merge two versions of a database.";
  const lost = learned(sc, "theirs");
  $("without-text").replaceChildren("The usual fix is to keep one branch's copy. Keep ", tag(sc, "ours"),
    ...(lost.length ? ["'s, and everything ", tag(sc, "theirs"), " learned is gone:"] : ["'s. Here nothing is lost, by luck."]));
  $("lost").replaceChildren(...lost.map((x) => el("li", { class: "c-theirs" }, x.text)));
  $("graft-cmd").textContent = `$ graft resolve ${sc.store}`;
  renderWith();
}

// The right-hand side depends on the view: the merge as it stands, or the merge after one of the choices.
function renderWith() {
  const sc = data.scenarios[state.s], view = state.view;
  const decided = view !== "merged" ? view.split(":") : null;
  const open = decided ? sc.conflicts.find((c) => c.id === decided[0]).outcomes[decided[1]].open.length : sc.conflicts.length;
  const verdict = $("with-verdict");
  if (!sc.conflicts.length) { verdict.className = "verdict ok"; verdict.textContent = "Merged. Every change from both branches is kept, ready to commit."; }
  else if (open) { verdict.className = "verdict wait"; verdict.textContent = `Graft stops and asks ${open === 1 ? "one question" : plural(open, "question")}. It will not guess.`; }
  else { verdict.className = "verdict ok"; verdict.textContent = "Merged with your answer, ready to commit."; }
  const did = sc.notes.filter((t) => !/\(1 fact\) in time order$/.test(t)).map((t) => t.replace(/^Rebuilt the correction chain of (\S+) \((\d+) facts\) in time order$/,
    (m, slot, n) => `Put the ${n} answers to ${slot} in the order they were learned, so the newest is current.`));
  if (!sc.conflicts.length && !did.length) did.push("Took every change from both branches.");
  $("did").replaceChildren(...did.map((t) => el("li", {}, t)));
  $("asks").replaceChildren(...sc.conflicts.map((c) => ask(sc, c)));
  renderRules();
}

function ask(sc, c) {
  const chosen = state.view.startsWith(`${c.id}:`) ? state.view.split(":")[1] : null;
  const box = el("div", { class: `ask${chosen ? " done" : ""}` });
  let question, answers, names, result;
  if (c.kind === "same question") {
    const o = sc.graphs.ours.nodes.get(c.other), t = sc.graphs.theirs.nodes.get(c.node);
    question = "Do these two facts answer the same question?";
    answers = [["ours", o], ["theirs", t]].map(([side, n]) => el("div", { class: "answer" }, tag(sc, side),
      el("span", {}, el("q", {}, label(n).replace(/\.$/, "")), el("span", { class: "muted" }, ` under ${n.props.slot}`))));
    names = { same: "Yes, one question", different: "No, two questions" };
    result = { same: "one question, so the newer fact replaces the older", different: "two questions, so both facts stay current" }[chosen];
  } else {
    const n = sc.graphs.base.nodes.get(c.node) || sc.graphs.ours.nodes.get(c.node);
    const what = c.detail && n ? `${label(n)}'s ${c.detail}` : c.kind;
    question = c.detail ? `What is ${what}?` : `How should Graft settle this ${c.kind}?`;
    const value = (side) => { const x = sc.graphs[side].nodes.get(c.node); const v = x && c.detail ? x.props[c.detail] : undefined; return v === undefined ? "deleted" : String(v); };
    result = chosen && (c.detail ? `${what} is “${value(chosen)}”` : `kept ${who(sc, chosen)}'s`);
    answers = ["ours", "theirs"].map((side) => el("div", { class: "answer" }, tag(sc, side), el("span", {}, "says ", el("q", {}, value(side)))));
    names = { ours: `Keep ${who(sc, "ours")}'s`, theirs: `Keep ${who(sc, "theirs")}'s`, keep: "Keep it", drop: "Drop it" };
  }
  box.append(el("h3", {}, chosen ? `Answered: ${result}` : question), el("div", { class: "answers" }, answers),
    el("div", { class: "choices" }, c.choices.map((ch) => el("button", { class: "btn", type: "button", "aria-pressed": String(ch === chosen),
      onclick: () => setView(ch === chosen ? "merged" : `${c.id}:${ch}`) }, names[ch] || ch))));
  if (chosen) box.append(el("p", { class: "cmd" }, "An agent or a person records this with", el("br"),
    el("code", {}, `graft resolve ${sc.store} --choose ${c.id}=${chosen}`)));
  else box.append(el("p", { class: "note" }, "An agent answers through Graft's MCP tools; a person with graft resolve --choose. Pick one to see the result."));
  return box;
}

async function renderRules() {
  const sc = data.scenarios[state.s], view = state.view, names = Object.keys(sc.invariants || {});
  if (!names.length) { $("rules").replaceChildren(); return; }
  const rows = await Promise.all(names.map(async (name) => {
    try { return [name, (await cypher(dbName(state.s, view), sc.invariants[name])).rows[0].bad]; } catch { return [name, null]; }
  }));
  if (view !== state.view) return;
  const broken = rows.filter(([, bad]) => bad).length;
  $("rules").replaceChildren(el("li", {}, el("b", {}, "The memory's rules, checked with Cypher"),
    el("span", { class: broken ? "bad" : "ok" }, broken ? `${broken} broken` : `all ${rows.length} hold`)),
    ...rows.map(([name, bad]) => el("li", {}, el("span", {}, name[0].toUpperCase() + name.slice(1)),
      el("span", { class: bad ? "bad" : "ok num" }, bad == null ? "—" : bad ? plural(bad, "problem") : "OK"))));
}

const ARROW = '<svg viewBox="0 0 24 12" aria-hidden="true"><path d="M23 6H3M8 1L3 6l5 5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
function renderMemory() {
  const sc = data.scenarios[state.s], view = state.view;
  $("memory-sec").hidden = !memory(sc);
  if (!memory(sc)) return;
  $("key").replaceChildren(...["base", "ours", "theirs"].map((side) => el("span", { class: `c-${side}` }, side === "base" ? `already in ${who(sc, "base")}` : `learned by ${who(sc, side)}`)));
  const rows = chains(sc, view), problems = rows.filter((r) => r.problem).length;
  if (view === "merged") for (const c of sc.conflicts) if (c.kind === "same question") {
    const asked = rows.filter((r) => [c.node, c.other].includes(r.chain.at(-1).k));
    for (const r of asked) { r.problem = true; r.why = `same question as ${asked.find((x) => x !== r)?.slot ?? "another row"}?`; }
  }
  $("memory-h").textContent = view === "merged" ? "The memory after the merge" : "The memory after your answer";
  $("memory-note").textContent = rows.some((r) => r.why)
    ? "The two rows in red each have a current answer. If they are one question, the memory gives two answers to it."
    : problems
    ? `As merged so far, ${plural(problems, "row")} below would give a second current answer to the same question. That is why Graft asks.`
    : view === "merged" && sc.conflicts.length ? `The open question is left as it was until it is answered.`
      : `Each row is one question the memory answers. The current answer comes first, then the answers it replaced, newest to oldest.`;
  $("slots").replaceChildren(...rows.map((r) => el("div", { class: `slot${r.problem ? " problem" : ""}` },
    el("div", { class: "q" }, r.slot, el("small", {}, r.why || (r.problem ? "two current answers" : plural(r.chain.length, "answer")))),
    el("div", { class: "chain" }, [...r.chain].reverse().flatMap((n, i) => {
      const now = n.props.closedAt == null, side = origin(sc, n.k);
      const card = el("div", { class: `fact c-${side} ${now ? "now" : "old"}` },
        el("span", { class: "t" }, label(n)),
        el("span", { class: "m" }, now ? el("b", {}, "Current. ") : "Replaced. ", `${when(n.props.recordedAt)}, ${side === "base" ? who(sc, "base") : who(sc, side)}`,
          n.props.slot !== r.slot ? ` (was ${n.props.slot})` : ""));
      if (!i) return [card];
      const a = el("div", { class: "arrow", title: "replaced" }); a.innerHTML = ARROW;
      return [a, card];
    })))));
}

// ---------------------------------------------------------------- look closer: the whole graph
const W = 1000, H = 560;
function layout(sc) {
  const nodes = new Map(), links = new Map();
  for (const g of Object.values(sc.graphs)) { g.nodes.forEach((n, k) => nodes.set(k, n)); g.rels.forEach((r, id) => links.set(id, r)); }
  return memory(sc) ? memoryLayout(nodes, [...links.values()]) : forceLayout(nodes, [...links.values()]);
}

// Memory: one column per question (slot), facts stacked oldest first; each session sits under the facts it produced,
// and each person or project above the facts about it, so most lines run straight up or down.
const LEFT = 150;
function memoryLayout(nodes, links) {
  const pos = new Map(), all = [...nodes.values()];
  const slots = [...new Set(all.filter(isFact).map((n) => n.props.slot))].sort();
  const colW = (W - LEFT - 16) / Math.max(1, slots.length), colX = (slot) => LEFT + slots.indexOf(slot) * colW + 16;
  for (const slot of slots) {
    const chain = all.filter((n) => isFact(n) && n.props.slot === slot).sort((a, b) => time(a.props.recordedAt).localeCompare(time(b.props.recordedAt)));
    chain.forEach((n, i) => pos.set(n.k, { x: colX(slot), y: H * BANDS.Fact + (i - (chain.length - 1) / 2) * 44 }));
  }
  const spread = (items, y, xOf, gap) => {          // place at their wished x, then push apart so none overlap
    const placed = items.map((n) => ({ n, x: xOf(n) })).sort((a, b) => a.x - b.x);
    placed.forEach((p, i) => { if (i && p.x < placed[i - 1].x + gap) p.x = placed[i - 1].x + gap; });
    const over = placed.length ? placed.at(-1).x - (W - 30) : 0;
    if (over > 0) placed.forEach((p) => { p.x = Math.max(LEFT, p.x - over); });
    placed.forEach((p) => pos.set(p.n.k, { x: p.x, y }));
  };
  const near = (k, types) => links.filter((r) => types.includes(r.type) && (r.s === k || r.e === k)).map((r) => (r.s === k ? r.e : r.s))
    .map((o) => pos.get(o)).filter(Boolean);
  const mean = (ps, fallback) => (ps.length ? ps.reduce((t, p) => t + p.x, 0) / ps.length : fallback);
  spread(all.filter((n) => kind(n.labels) === "Episode"), H * BANDS.Episode, (n) => mean(near(n.k, ["FROM"]), W - 40), 46);
  spread(all.filter((n) => kind(n.labels) === "Entity"), H * BANDS.Entity, (n) => mean(near(n.k, ["ABOUT", "MENTIONS"]), W - 40), 76);
  spread(all.filter((n) => !pos.has(n.k)), H * 0.5, () => W - 40, 46);
  return pos;
}

function forceLayout(nodes, links) {
  const ns = [...nodes.values()].map((n, i) => ({ id: n.k, x: 60 + (i * 877) % 880, y: H / 2 }));
  d3.forceSimulation(ns)
    .force("link", d3.forceLink(links.map((r) => ({ source: r.s, target: r.e }))).id((d) => d.id).distance(90).strength(0.3))
    .force("charge", d3.forceManyBody().strength(-380))
    .force("collide", d3.forceCollide(40))
    .force("x", d3.forceX(W / 2).strength(0.03)).force("y", d3.forceY(H / 2).strength(0.06))
    .stop().tick(400);
  return new Map(ns.map((d) => [d.id, { x: Math.max(40, Math.min(W - 40, d.x)), y: Math.max(28, Math.min(H - 28, d.y)) }]));
}

function classify(sc, view) {
  const g = sc.graphs, base = g.base, cur = g[view], out = { nodes: new Map(), rels: new Map() };
  const same = (a, b) => a && b && stable(a.props) === stable(b.props);
  const from = (key, k) => {
    const x = cur[k].get(key), b = base[k].get(key);
    if (view === "base") return "neutral";
    if (view === "ours" || view === "theirs") return !b ? view : same(x, b) ? "neutral" : view;
    if (same(x, b)) return "neutral";
    if (same(x, g.ours[k].get(key))) return "ours";
    if (same(x, g.theirs[k].get(key))) return "theirs";
    return "graft";
  };
  cur.nodes.forEach((n, k) => out.nodes.set(k, { ...n, cls: from(k, "nodes") }));
  cur.rels.forEach((r, id) => out.rels.set(id, { ...r, cls: from(id, "rels") }));
  base.nodes.forEach((n, k) => { if (!cur.nodes.has(k)) out.nodes.set(k, { ...n, cls: "ghost" }); });
  if (view === "merged") for (const c of sc.conflicts) for (const k of [c.node, c.other]) if (k && out.nodes.has(k)) out.nodes.get(k).cls += " conflict";
  return out;
}

const svg = d3.select("#graph").attr("viewBox", `0 0 ${W} ${H}`);
const defs = svg.append("defs");
for (const c of ["neutral", "ours", "theirs", "graft", "ghost", "conflict"]) {
  defs.append("marker").attr("id", `arrow-${c}`).attr("viewBox", "0 -4 8 8").attr("refX", 7).attr("markerWidth", 6)
    .attr("markerHeight", 6).attr("orient", "auto").append("path").attr("d", "M0,-4L8,0L0,4").style("fill", `var(--${c})`);
}
const bandLayer = svg.append("g"), edgeLayer = svg.append("g"), nodeLayer = svg.append("g");
const symbol = { Entity: d3.symbolCircle, Fact: d3.symbolSquare, Episode: d3.symbolDiamond, other: d3.symbolCircle };
const size = { Entity: 260, Fact: 170, Episode: 120, other: 170 };

function drawGraph() {
  const sc = data.scenarios[state.s], pos = sc.layout, g = classify(sc, state.graphView);
  bandLayer.selectAll("text").data(memory(sc) ? Object.entries(BANDS) : []).join("text").attr("class", "band")
    .attr("x", 14).attr("y", ([, f]) => H * f + 4).text(([name]) => ({ Entity: "People and projects", Fact: "Facts", Episode: "Agent sessions" })[name]);
  // Straight lines; unchanged ones stay faint so what each branch added stands out.
  edgeLayer.selectAll("line").data([...g.rels.values()], (d) => d.id).join("line")
    .attr("class", (d) => `edge ${d.type} ${d.cls}`)
    .each(function (d) {
      const a = pos.get(d.s), b = pos.get(d.e), dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1, pad = 13;
      d3.select(this).attr("x1", a.x + (dx / len) * pad).attr("y1", a.y + (dy / len) * pad)
        .attr("x2", b.x - (dx / len) * (pad + 3)).attr("y2", b.y - (dy / len) * (pad + 3));
    })
    .attr("marker-end", (d) => (d.cls === "neutral" ? null : `url(#arrow-${d.cls})`))
    .on("mouseenter", (ev, d) => tip(ev, d.type, d.props)).on("mousemove", moveTip).on("mouseleave", hideTip);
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
    .on("mouseenter", (ev, d) => tip(ev, `:${d.labels.join(":")}`, d.props)).on("mousemove", moveTip).on("mouseleave", hideTip)
    .call((n) => {
      n.select("path.shape").attr("d", (d) => d3.symbol(symbol[kind(d.labels)], size[kind(d.labels)])());
      const right = (d) => memory(sc) && isFact(d);
      n.select("text").attr("text-anchor", (d) => (right(d) ? "start" : "middle")).attr("x", (d) => (right(d) ? 12 : 0))
        .attr("y", (d) => (right(d) ? 4 : kind(d.labels) === "Episode" ? 20 : 25))
        .text((d) => short(label(d), right(d) ? Math.max(10, Math.floor(((W - LEFT) / Math.max(1, sc.slots) - 30) / 7)) : 18));
    });
}

function tip(ev, head, props) {
  const t = $("tip");
  t.replaceChildren(el("b", {}, head), ...Object.entries(props).flatMap(([k, v]) => [el("br"), el("span", { class: "k" }, `${k} `),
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

const viewName = (sc, v) => (v === "base" ? `Before (${who(sc, "base")})` : v === "ours" || v === "theirs" ? who(sc, v)
  : v === "merged" ? "Merged" : `Merged, answer: ${v.split(":")[1]}`);
function renderGraphControls() {
  const sc = data.scenarios[state.s];
  $("versions").replaceChildren(...views(sc).map((v) => el("button", { type: "button", "data-v": v, "aria-pressed": String(v === state.graphView),
    onclick: () => { state.graphView = v; renderGraphControls(); drawGraph(); } }, viewName(sc, v))));
  $("graph-key").replaceChildren(...[["ours", `from ${who(sc, "ours")}`], ["theirs", `from ${who(sc, "theirs")}`], ["graft", "changed by the merge"], ["conflict", "in question"]]
    .map(([c, t]) => el("span", { style: `--c: var(--${c})` }, t)));
}

// ---------------------------------------------------------------- console
const MEMORY_SAMPLES = [
  ["Current answers", "MATCH (f:Fact) WHERE f.closedAt IS NULL\nRETURN f.slot AS question, f.text AS answer\nORDER BY question"],
  ["Correction chains", "MATCH p = (f:Fact)-[:SUPERSEDES*]->(old:Fact)\nWHERE f.closedAt IS NULL AND NOT (old)-[:SUPERSEDES]->()\nRETURN f.slot AS question, [n IN nodes(p) | n.text] AS newest_first"],
  ["Where facts came from", "MATCH (f:Fact)-[:FROM]->(e:Episode)\nRETURN f.text AS fact, e.session AS session, e.at AS at\nORDER BY at"],
];
const GENERIC_SAMPLES = [
  ["Labels", "MATCH (n) UNWIND labels(n) AS label\nRETURN label, count(*) AS nodes ORDER BY nodes DESC"],
  ["Relationship types", "MATCH ()-[r]->() RETURN type(r) AS type, count(*) AS n ORDER BY n DESC"],
];
function renderConsole() {
  const sc = data.scenarios[state.s], samples = memory(sc) ? MEMORY_SAMPLES : GENERIC_SAMPLES;
  $("db").replaceChildren(...views(sc).map((v) => new Option(viewName(sc, v), v)));
  $("db").value = "merged";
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
      el("table", {}, el("thead", {}, el("tr", {}, env.columns.map((c) => el("th", {}, c)))),
        el("tbody", {}, env.rows.map((row) => el("tr", {}, env.columns.map((c) => el("td", {}, cell(row[c]))))))),
      el("div", { class: "meta num" }, `${plural(env.rows.length, "row")} in ${ms} ms, run by Relate in this tab on ${viewName(data.scenarios[state.s], $("db").value).toLowerCase()}`));
  } catch (err) {
    out.replaceChildren(el("div", { class: "err" }, err.message));
  }
}

// ---------------------------------------------------------------- state
function setView(view) {
  state.view = view;
  renderWith();
  renderMemory();
}

function selectScenario(i) {
  state.s = i;
  document.querySelectorAll("#tabs button").forEach((b, j) => (i === j ? b.setAttribute("aria-current", "page") : b.removeAttribute("aria-current")));
  const sc = data.scenarios[i];
  sc.layout ||= layout(sc);
  sc.slots ||= new Set(Object.values(sc.graphs).flatMap((g) => [...g.nodes.values()]).filter(isFact).map((n) => n.props.slot)).size;
  state.view = "merged";
  state.graphView = "merged";
  nodeLayer.selectAll("*").remove();
  edgeLayer.selectAll("*").remove();
  renderIntro(); renderLearned(); renderVersus(); renderMemory(); renderGraphControls(); drawGraph(); renderConsole(); runQuery();
  $("closer").open = !memory(sc);                   // without the memory rows, the graph is the picture
}

$("run").onclick = runQuery;
$("db").onchange = runQuery;
$("cypher").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); runQuery(); } });

load().then(() => {
  renderTabs();
  state.ready = true;
  selectScenario(Math.min(Number(location.hash.slice(1)) || 0, data.scenarios.length - 1));   // #1 opens the second scenario
}).catch((err) => {
  const engine = /relate\.js|relate_bg|dynamically imported module/.test(err.message);
  $("title").textContent = "Could not load the merge";
  $("story").textContent = engine
    ? "Could not download Relate's WebAssembly build from cdn.jsdelivr.net. The viewer needs a network connection."
    : err.message;
  console.error(err);
});

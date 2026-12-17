// Shared data + helpers for every cockpit layout version.
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

const FLAG_ORDER = ["differs_from_order", "side_mismatch", "side_missing", "side_added"];
const FLAG_NAME = {
  differs_from_order: "DIFFERS FROM ORDER",
  side_mismatch: "SIDE MISMATCH",
  side_missing: "SIDE MISSING",
  side_added: "SIDE FROM NOTE",
};
const FLAG_COLOR = {differs_from_order: "orange", side_mismatch: "red", side_missing: "yellow", side_added: "blue"};
const SEVERITY = {side_mismatch: 4, differs_from_order: 3, side_missing: 2, side_added: 1};

const State = {mode: "demo", studies: [], idx: 0, model: "", hasKey: false, tab: null};

async function load(mode) {
  const r = await fetch(`/api/studies?mode=${mode}`);
  const d = await r.json();
  State.mode = mode; State.studies = d.studies; State.model = d.model; State.hasKey = d.has_key;
  State.idx = Math.min(State.idx, State.studies.length - 1);
}

async function generate(id) {
  const r = await fetch("/api/generate", {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify({id, model: State.model})});
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || r.statusText);
  const i = State.studies.findIndex(s => s.id === id);
  State.studies[i] = d;
}

function flagsOf(s) { return s.view ? s.view.flags.filter(f => f.kind !== "order_nonspecific") : []; }
function flagKinds(s) { return new Set(flagsOf(s).map(f => f.kind)); }
function topFlag(s) {
  let best = null;
  for (const f of flagsOf(s)) if (!best || SEVERITY[f.kind] > SEVERITY[best.kind]) best = f;
  return best;
}

// "CT Abdomen and Pelvis without contrast (stone protocol)" -> compact form for the worklist
function shortExam(o) {
  let x = o.exam
    .replace(/Abdomen and Pelvis/i, "A/P").replace(/without contrast/i, "w/o").replace(/with IV contrast/i, "w/")
    .replace(/with contrast/i, "w/").replace(/Transabdominal and Transvaginal/i, "TA/TV")
    .replace(/pulmonary embolism protocol/i, "PE").replace(/Lower Extremity/i, "LE").replace(/Unilateral/i, "")
    .replace(/Abdomen Limited/i, "Abd ltd").replace(/with Doppler/i, "+Doppler").replace(/without and with/i, "w/o+w")
    .replace(/, *3\+? views/i, "").replace(/, *2 views/i, "").replace(/Venous Duplex/i, "venous")
    .replace(/\(stone protocol\)/i, "stone").replace(/with CT Head w\/o/i, "+ CT head").replace(/[(),]/g, " ")
    .replace(/\s+/g, " ").trim();
  if (o.laterality) x += ` ${o.laterality[0].toUpperCase()}`;
  return x;
}

// Sentence with the "evaluate for" target emphasized and side words marked.
function sentenceHTML(s) {
  const v = s.view, o = s.encounter.order;
  let text = esc(v.output.indication);
  const k = text.search(/;?\s*evaluate for/i);
  let head = k >= 0 ? text.slice(0, k) : text, tail = k >= 0 ? text.slice(k) : "";
  const mismatch = flagKinds(s).has("side_mismatch");
  const sideCls = mismatch ? "side bad" : "side";
  // mark only the documented side (the word the reader must check against the order)
  const side = ["left", "right", "bilateral"].includes(v.output.documented_side) ? v.output.documented_side : null;
  const mark = t => side ? t.replace(new RegExp(`\\b${side}\\b`, "gi"), m => `<span class="${sideCls}">${m}</span>`) : t;
  // underline the first mention in the history, and every mention in the target
  if (side) { let done = false; head = head.replace(new RegExp(`\\b${side}\\b`, "gi"), m => done ? m : (done = true, `<span class="${sideCls}">${m}</span>`)); }
  if (tail) {
    tail = tail.replace(/^(;?\s*)(evaluate for)\s+(.*)$/i, (_, a, b, c) =>
      `${a}<span class="evk">${b}</span> <span class="evt">${mark(c)}</span>`);
  }
  return head + tail;
}

function sideOf(o) { return o.laterality ? o.laterality[0].toUpperCase() : "—"; }
function noteSide(v) {
  const d = v.output.documented_side;
  return {left: "L", right: "R", bilateral: "B", not_documented: "?", not_applicable: "—"}[d];
}
function hhmm(ts) { return ts.slice(11, 16); }
function contrastLabel(c) { return c === "iodinated" ? "IODINATED IV" : c === "gadolinium" ? "GADOLINIUM IV" : "NO IV CONTRAST"; }

function bindKeys(handlers) {
  document.addEventListener("keydown", e => {
    if (e.target.matches("input, textarea") || e.metaKey || e.ctrlKey || e.altKey) return;
    const h = handlers[e.key];
    if (h) { e.preventDefault(); h(e); }
  });
}

// Deep link: page.html#ED-001 opens that study; the hash follows the selection.
function pickFromHash() {
  const id = decodeURIComponent(location.hash.slice(1));
  const i = State.studies.findIndex(s => s.id === id);
  if (i >= 0) State.idx = i;
}
function syncHash() { const s = State.studies[State.idx]; if (s) history.replaceState(null, "", "#" + s.id); }

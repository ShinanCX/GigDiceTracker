/* Shared helpers for overlay and control panel. */
const GIG = (() => {
  const WIN = 7;

  // Die outlines in a 100x100 box, plus where the number sits.
  const SHAPES = {
    4:  { poly: "50,5 96,90 4,90", ty: 70, fs: 34 },
    6:  { poly: "12,12 88,12 88,88 12,88", ty: 52, fs: 44, rx: 10 },
    8:  { poly: "50,3 97,50 50,97 3,50", ty: 52, fs: 38 },
    10: { poly: "50,3 96,44 50,97 4,44", ty: 52, fs: 36, facets: "4,44 50,60 96,44 M50,60 50,97" },
    12: { poly: pentagon(), ty: 56, fs: 38, facets: inner(pentagon(0.55)) },
    20: { poly: "50,3 91,26 91,74 50,97 9,74 9,26", ty: 56, fs: 34,
          facets: "50,3 50,22 M9,26 26,66 M91,26 74,66 M26,66 74,66 50,22 26,66 M26,66 9,74 M74,66 91,74 M50,97 50,82" },
  };

  function pentagon(scale = 1) {
    const pts = [];
    for (let i = 0; i < 5; i++) {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / 5;
      pts.push((50 + 48 * scale * Math.cos(a)).toFixed(1) + "," + (54 + 48 * scale * Math.sin(a)).toFixed(1));
    }
    return pts.join(" ");
  }
  function inner(poly) { const p = poly.split(" "); return p.join(" ") + " " + p[0]; }

  function facetPath(f) {
    // "x,y x,y M x,y ..." -> SVG path
    return f.split(" M").map(seg => "M" + seg.trim().split(" ").join(" L")).join(" ");
  }

  /** SVG markup for a die. opts: {value, cls} */
  function dieSVG(sides, value, cls = "") {
    const s = SHAPES[sides];
    const shape = s.rx
      ? `<rect class="die-body" x="12" y="12" width="76" height="76" rx="${s.rx}"/>`
      : `<polygon class="die-body" points="${s.poly}"/>`;
    const facets = s.facets ? `<path class="die-facet" d="${facetPath(s.facets)}"/>` : "";
    const txt = value == null ? `d${sides}` : value;
    const fs = value == null ? s.fs * (sides >= 10 ? 0.72 : 0.8) : (String(value).length > 1 ? s.fs * 0.85 : s.fs);
    return `<svg class="die ${cls}" viewBox="0 0 100 100" aria-label="d${sides} ${value ?? ""}">
      ${shape}${facets}
      <text class="die-val" x="50" y="${s.ty}" font-size="${fs}" dominant-baseline="middle" text-anchor="middle">${txt}</text>
    </svg>`;
  }

  function gigs(state, p) {
    return state.dice.filter(d => d.zone === "gig" && d.controller === p).sort((a, b) => a.order - b.order);
  }
  function fixer(state, p) {
    return state.dice.filter(d => d.zone === "fixer" && d.owner === p).sort((a, b) => a.sides - b.sides);
  }
  function cred(state, p) {
    const g = gigs(state, p);
    return g.length ? g.reduce((n, d) => n + d.value, 0) : null; // null = "Null" (rule 11.2.3)
  }
  /** ids of dice that form value-pairs inside one Gig area (rule 6.5) */
  function pairedIds(state, p) {
    const byVal = {};
    gigs(state, p).forEach(d => (byVal[d.value] = byVal[d.value] || []).push(d.id));
    const out = new Set();
    Object.values(byVal).forEach(ids => ids.slice(0, ids.length - (ids.length % 2)).forEach(i => out.add(i)));
    return out;
  }
  // ---- match (mirrors game.py: score, match_winner, chooser)
  function score(state, p) {
    return state.match.results.filter(w => w === p).length + (state.winner === p ? 1 : 0);
  }
  function winsNeeded(state) { return state.match.format === 3 ? 2 : 1; }
  function gameOver(state) { return !!(state.winner || state.draw); }
  function matchOver(state) {
    if (!state.match.format) return false;
    return !!state.match.final || [1, 2].some(p => score(state, p) >= winsNeeded(state));
  }
  /** match winner by standing; null while running or on a match draw */
  function matchWinner(state) {
    if (!matchOver(state)) return null;
    const s1 = score(state, 1), s2 = score(state, 2);
    return s1 > s2 ? 1 : s2 > s1 ? 2 : null;
  }

  // ---- match clock: the server sends the remaining seconds; we count down locally between updates
  let clk = null, clkAt = 0, sb = null;
  function setTimer(t, sideboard) { clk = t; clkAt = performance.now(); sb = sideboard || null; }
  /** sideboard countdown in seconds (0 = time is up), or null when no sideboarding is running */
  function sideboardLeft() {
    return sb ? Math.max(0, sb.remaining - (performance.now() - clkAt) / 1000) : null;
  }
  function timerInfo() {
    if (!clk || !clk.duration) return null;
    const rem = clk.running ? Math.max(0, clk.remaining - (performance.now() - clkAt) / 1000) : clk.remaining;
    return { ...clk, remaining: rem };
  }
  function clock(sec) {
    const s = Math.ceil(sec), m = Math.floor(s / 60);
    return `${String(m).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }
  function knockout(state) { return state.match.stage === "knockout"; }
  /** knockout game 1: no roll-off, the higher seed chooses (the host enters it) */
  function seedChooses(state) { return knockout(state) && state.match.game === 1; }
  /** Text for the match-end procedure, e.g. "Extra turn 2/3", or null */
  function endProcLabel(state) {
    const tu = state.timeUp;
    if (!tu || !tu.turn || gameOver(state)) return null;
    if (tu.sudden) return "More Gigs wins";   // knockout, after the 3 extra turns
    const k = state.turn - tu.turn;
    return k <= 0 ? `Finish turn ${tu.turn}` : `Extra turn ${k}/3`;
  }
  function chooser(state) {
    const r = state.match.results;
    if (state.match.game > 1 && r.length) return 3 - r[r.length - 1];
    if (seedChooses(state)) return null;
    return state.rollOff ? state.rollOff.winner : null;
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  /** Live state stream. onState(payload), onStatus(connected:boolean) */
  function connect(onState, onStatus = () => {}) {
    let es;
    const open = () => {
      es = new EventSource("/events");
      es.onopen = () => onStatus(true);
      es.onmessage = e => onState(JSON.parse(e.data));
      es.onerror = () => {
        onStatus(false);
        if (es.readyState === EventSource.CLOSED) setTimeout(open, 2000);
      };
    };
    open();
  }

  const params = new URLSearchParams(location.search);

  return { WIN, dieSVG, gigs, fixer, cred, pairedIds, score, winsNeeded, gameOver, matchOver, matchWinner, chooser,
           setTimer, timerInfo, sideboardLeft, clock, knockout, seedChooses, endProcLabel, esc, connect, params };
})();

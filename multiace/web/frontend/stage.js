// Live picture of the machine: one to four ACE units on top, their spools, the tubes and the toolheads of the U1.
// Product pictures, moved with transforms only. createStage(root, on) -> {update, tick, destroy}; on() runs when the layout changed.

/* ==================================================================================================================
   PICTURE GEOMETRY. When a picture in img/ is replaced, change the numbers here and nowhere else.
   px   = size of the picture file in pixels; boxes and positions inside a picture are in these pixels.
   All other numbers are in drawing units: the drawing is R units wide, its height follows from the layout.
   ================================================================================================================== */
const R = 1000;
const UNIT = {                                                       // one ACE unit, seen from the front
  file: "ace", px: [1090, 688],
  spools: [[95, 107, 216, 296], [328, 107, 213, 296], [557, 107, 215, 296], [784, 107, 224, 296]], // x, y, w, h; spool1..4.webp have these sizes
  leds: {x: [193, 428, 662, 896], y: 415, w: 40, h: 9},              // slot lights: middle x, top y
  names: {x: [193, 428, 662, 896], w: 226, y: 100, h: 526},         // button and name of a slot: middle x, width, top y, height
  tag: {y: 26, h: 60},                                               // "MMU 1" on the lid, shown with two units or more
  heat: [78, 92, 934, 346],                                         // glow while drying: x, y, w, h
};
const BODY = {file: "body", x: 160, w: 680, h: 869,                  // the U1 with its open top
  well: [[102, 39], [577, 39], [609, 272], [75, 272]],               // the opening: back left, back right, front right, front left
  lip: .3125,                                                        // everything below this share of the height stands in front of the toolheads
  cut: .8,                                                           // share of the printer that shows below two rows of units
  floor: [-30, 838, 740, 60], job: [286, 584, 108, 84], dots: {x: [499, 517, 535, 553], y: 350, d: 10}, rods: [[60, 118, 560, 8], [60, 166, 560, 8]]};  // x, y, w, h
const HEAD = {file: "head", w: 90, h: 177, y: 16, tube: 45, x: [308, 405, 502, 599], label: [96, 212, 54]};   // x = where the tube enters, "tube" from the left edge of the picture; label = width, y, height
const CAR = {file: "carriage", w: 88, h: 170, y: 72, park: 698, rest: 20, out: 32};   // the carriage that fetches the heads; "out" = how far it comes forward with a head
const LAYOUT = {
  rows: {1: [1], 2: [2], 3: [1, 2], 4: [2, 2]},                      // units per row, from the top
  width: {1: 520, 2: 425}, narrow: 640,                              // width of a unit: alone, two in a row, alone on a phone
  phone: 420,                                                        // pictures narrower than this many CSS pixels use "narrow"
  gapX: 64, gapRow: 54, gapBody: 44, riser: 380,                     // between units (the tubes of the upper row come down here), between rows, to the printer; riser = width of the stand
};
/* ============================================== end of the picture geometry ============================================== */

const NS = "http://www.w3.org/2000/svg";
const el = (t, c, p) => { const e = document.createElement(t); if (c) e.className = c; if (p) p.appendChild(e); return e; };
const sv = (t, a, p) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (p) p.appendChild(e); return e; };
const img = (n, c, p) => { const e = el("img", c, p); e.src = "img/" + n + ".webp"; e.alt = ""; e.draggable = false; e.decoding = "async"; return e; };
const pic = n => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = "img/" + n + ".webp"; });
const ease = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const rgb = h => { const m = /^#?([0-9a-f]{6})/i.exec(h || ""); return m ? [0, 2, 4].map(i => Math.max(30, parseInt(m[1].substr(i, 2), 16))) : null; };

export async function createStage(root, on) {
  const [light] = await Promise.all([Promise.all([1, 2, 3, 4].map(n => pic("spool" + n))), ...[UNIT, BODY, HEAD, CAR].map(p => pic(p.file))]);
  const still = matchMedia("(prefers-reduced-motion: reduce)"), touch = matchMedia("(hover: none)");
  root.textContent = "";
  const rig = el("div", "rg", root), back = el("div", "rg-l rg-back", rig);
  let B = 0, H = BODY.h, X = BODY.x, W = 0, made = "", units = [], heads = [], racks = [], data = null, tubes = [], feed = null;

  // ---- printer ----
  const floor = el("i", "rg-floor", back);
  const riser = el("i", "rg-riser", back);
  const body = img(BODY.file, "rg-body", back);
  const wires = sv("svg", {class: "rg-l rg-wires", viewBox: `0 0 ${R} ${H}`, "aria-hidden": "true"}, rig);
  const top = el("div", "rg-l rg-top", rig);                         // the units stand in front of the tubes of the row above
  const deck = el("div", "rg-l rg-deck", rig), rail = el("div", "rg-l rg-rail", rig), rods = el("div", "rg-l rg-gantry", rail), gantry = el("div", "rg-l rg-gantry", rig);
  const rodA = el("i", "rg-rod", rods), rodB = el("i", "rg-rod", rods), hold = el("div", "rg-hold", gantry);
  const car = img(CAR.file, "rg-car", hold), near = el("div", "rg-l rg-front", rig);
  const front = img(BODY.file, "rg-body", near); front.style.clipPath = `inset(${BODY.lip * 100}% 0 0 0)`;   // the front panel again, in front of heads and carriage
  const job = el("div", "rg-job", near), jobFill = el("i", "", job), dots = BODY.dots.x.map(() => el("i", "rg-dot", near));
  for (let i = 0; i < 4; i++) {
    const b = el("div", "rg-head", deck); b.dataset.k = "h" + i;
    const im = img(HEAD.file, "", b), fit = el("i", "rg-fit", b), hot = el("i", "rg-hot", b);
    heads.push({b, im, fit, hot, x: 0, y: 0});
  }
  const pc = (v, of = R) => (v / of * 100).toFixed(3) + "%";
  function put(e, x, y, w, h) { e.style.left = pc(x); e.style.top = pc(y, H); if (w != null) e.style.width = pc(w); if (h != null) e.style.height = pc(h, H); }

  // ---- layout; runs again when a unit is added or removed and when the picture gets phone-sized ----
  const narrow = () => root.clientWidth > 0 && root.clientWidth < LAYOUT.phone;
  function layout(n) {
    const [pw, ph] = UNIT.px, rows = LAYOUT.rows[n] || LAYOUT.rows[4], two = Math.max(...rows) > 1;
    W = two ? LAYOUT.width[2] : narrow() ? LAYOUT.narrow : LAYOUT.width[1];
    const uh = W * ph / pw, span = c => W * c + LAYOUT.gapX * (c - 1), wide = span(Math.max(...rows)), left = (R - wide) / 2;
    const last = (uh + LAYOUT.gapRow) * (rows.length - 1); B = last + uh + LAYOUT.gapBody; const cut = rows.length > 1; H = B + Math.round(BODY.h * (cut ? BODY.cut : 1)); rig.classList.toggle("cut", cut);
    rig.style.setProperty("--ar", R / H); wires.setAttribute("viewBox", `0 0 ${R} ${H}`);
    const at = (e, q) => put(e, X + q[0], B + q[1], q[2], q[3]);
    at(body, [0, 0, BODY.w, BODY.h]); at(front, [0, 0, BODY.w, BODY.h]); at(floor, BODY.floor); at(rodA, BODY.rods[0]); at(rodB, BODY.rods[1]); at(job, BODY.job);
    put(riser, (R - LAYOUT.riser) / 2, last + uh - 16, LAYOUT.riser, LAYOUT.gapBody + 32);
    rail.style.clipPath = `polygon(${BODY.well.map(q => pc(X + q[0]) + " " + pc(B + q[1], H)).join(",")})`;
    dots.forEach((e, i) => put(e, X + BODY.dots.x[i] - BODY.dots.d / 2, B + BODY.dots.y - BODY.dots.d / 2, BODY.dots.d, BODY.dots.d));
    put(hold, 0, B + CAR.y, CAR.w, CAR.h);
    heads.forEach((h, i) => { put(h.b, HEAD.x[i] - HEAD.tube, B + HEAD.y, HEAD.w, HEAD.h); });
    units.forEach(u => u.box.remove()); units = []; racks.forEach(e => e.remove()); racks = [];
    riser.style.display = n > 1 ? "none" : "";
    if (n > 1) {                                                     // two units and more stand on a plain rack behind the printer
      const bar = (c, x, y, w, h) => { const e = el("i", c, back); back.insertBefore(e, body); put(e, x, y, w, h); racks.push(e); };
      bar("rg-post", left - 14, uh - 6, 10, H - uh + 6); bar("rg-post", left + wide + 4, uh - 6, 10, H - uh + 6);
      rows.forEach((c, row) => bar("rg-shelf", left - 14, row * (uh + LAYOUT.gapRow) + uh - 5, wide + 28, 13));
    }
    rows.forEach((c, row) => {
      for (let k = 0; k < c && units.length < n; k++) {
        const x = (R - span(c)) / 2 + k * (W + LAYOUT.gapX), y = row * (uh + LAYOUT.gapRow), box = el("div", "rg-ace", top); put(box, x, y, W, uh); img(UNIT.file, "rg-ace-i", box);
        const inside = (e, q) => { e.style.left = q[0] / pw * 100 + "%"; e.style.top = q[1] / ph * 100 + "%"; e.style.width = q[2] / pw * 100 + "%"; e.style.height = q[3] / ph * 100 + "%"; };
        const heat = el("i", "rg-heat", box); inside(heat, UNIT.heat);
        const spools = UNIT.spools.map((q, s) => {
          const c = el("canvas", "rg-spool", box), led = el("i", "rg-led", box), l = UNIT.leds; c.width = q[2]; c.height = q[3];
          inside(c, q); inside(led, [l.x[s] - l.w / 2, l.y, l.w, l.h]);
          return {c, led, x: x + W * (q[0] + q[2] / 2) / pw, col: "", on: false, shift: 0};
        });
        units.push({box, heat, spools, x, y, h: uh});
      }
    });
  }

  // ---- one spool: filament colour x the light of the photo; "shift" makes it turn ----
  function paint(sp, s) {
    const g = sp.c.getContext("2d"), w = sp.c.width, h = sp.c.height, c = rgb(sp.col); g.globalCompositeOperation = "source-over"; g.clearRect(0, 0, w, h);
    if (!c) return;
    g.drawImage(light[s], 0, 0); g.globalCompositeOperation = "multiply"; g.fillStyle = `rgb(${c})`; g.fillRect(0, 0, w, h);
    if (sp.on) { // uneven winds moving past, slower near the top edge where the spool curves away
      for (let k = 0; k < 5; k++) {
        const t = ((k / 5 + sp.shift) % 1 + 1) % 1, y = h * (.12 + .88 * (1 - Math.cos(t * Math.PI / 2))), b = 5 + 16 * t;
        const l = g.createLinearGradient(0, y - b, 0, y + b); l.addColorStop(0, "#fff"); l.addColorStop(.5, k % 2 ? "#b9b9b9" : "#d6d6d6"); l.addColorStop(1, "#fff");
        g.fillStyle = l; g.fillRect(0, y - b, w, b * 2);
      }
    }
  }

  // ---- tubes: from under a spool through the riser into the top of a head ----
  function route(x0, y0, x1, y1) { const m = (y0 + y1) / 2; return `M${x0} ${y0} C${x0} ${m + 6} ${x1} ${m - 14} ${x1} ${y1}`; }
  // a tube of the upper row runs between the rows to the middle and comes down between the lower units, never behind one of them
  function around(t, x1, y1) {
    const {x: x0, y: y0, lane: q} = t, b = B - LAYOUT.gapBody - 16, s = Math.sign(q.x - x0) || 1, c = Math.min(13, Math.abs(q.x - x0) / 2);
    return `M${x0} ${y0 - 12} L${x0} ${q.y - c} Q${x0} ${q.y} ${x0 + s * c} ${q.y} L${q.x - s * c} ${q.y} Q${q.x} ${q.y} ${q.x} ${q.y + c} L${q.x} ${b}` + route(q.x, b, x1, y1).replace(/^M\S+ \S+/, "");
  }
  function lanes() {
    const up = tubes.filter(t => t.y < B - LAYOUT.gapBody - 60), side = [up.filter(t => t.x <= R / 2), up.filter(t => t.x > R / 2)];
    side.forEach((l, k) => l.sort((a, b) => Math.abs(b.x - R / 2) - Math.abs(a.x - R / 2)).forEach((t, n) => {   // from the outside to the middle
      const i = k ? up.length - 1 - n : n;
      t.lane = {x: R / 2 + (i - (up.length - 1) / 2) * 14, y: t.y + 18 + (l.length - 1 - n) * 9};
    }));
  }
  function drawTubes() {
    wires.textContent = ""; tubes = [];
    const paint = (cls, color) => {
      const g = sv("g", {class: "tb" + cls}, wires), p = ["tb-a", "tb-b", "tb-f", "tb-m", "tb-s"].map(c => sv("path", {class: c}, g));
      p[2].style.stroke = p[3].style.stroke = color || "transparent"; return {g, p};
    };
    // every unit is connected: one that feeds no head right now shows its empty tube, slot k leads to head k
    const fed = data.heads.map(d => (/^s(\d+)_/.exec((d && d.from) || "") || [])[1]), free = heads.map((h, i) => i).filter(i => fed[i] == null);
    const idle = {}; data.aces.forEach((a, u) => {
      if (fed.includes(String(a.idx)) || !units[u]) return;
      const i = free.includes(u) ? u : free.length ? free[0] : u % heads.length, k = free.indexOf(i), sp = units[u].spools[i]; if (k >= 0) free.splice(k, 1);
      idle[i] = 1; tubes.push({p: paint(" empty" + (a.offline ? " off" : ""), "").p, x: sp ? sp.x : units[u].x + W / 2, i, y: units[u].y + units[u].h});
    });
    heads.forEach((h, i) => {
      const d = data.heads[i] || {}, m = /^s(\d+)_(\d+)$/.exec(d.from || ""), ai = m ? data.aces.findIndex(a => a.idx === +m[1]) : -1, si = m && ai >= 0 ? data.aces[ai].slots.findIndex(s => s.idx === +m[2]) : -1;
      let src = ai >= 0 && units[ai] && units[ai].spools[si], u = ai; if (!src && idle[i] && !d.color) return;
      if (!src && !d.color) { u = data.aces.findIndex(a => a.active && !a.offline); if (u < 0) u = data.aces.findIndex(a => !a.offline); src = units[u] && units[u].spools[i]; }   // an empty head hangs on its slot
      const x = src ? src.x : HEAD.x[i];
      const {g, p} = paint(d.offline ? " off" : "", d.color);
      g.classList.toggle("empty", !d.color); g.classList.toggle("fail", !!d.fail); g.classList.toggle("run", !!d.op); g.classList.toggle("back", d.op === "unloading");
      if (src && data.aces[u].offline) g.classList.add("off");
      tubes.push({p, x, i, fed: !!d.color, y: src ? units[u].y + units[u].h : B - LAYOUT.gapBody});
    });
    lanes(); heads.forEach((h, i) => bend(i));
  }
  function bend(i) {
    const h = heads[i], x = HEAD.x[i] + h.x, y = B + HEAD.y + h.y - 6;
    tubes.forEach(t => { if (t.i !== i) return; const d = t.lane ? around(t, x, y) : route(t.x, t.y - 12, x, y); t.p.forEach(e => e.setAttribute("d", d)); });
    if (fill[i] !== null && fill[i] < 1) pour(i);
  }

  // ---- filament in a tube: its tip travels to the head while loading and back while unloading. The printer does not report
  // how far it is, so the tip stops shortly before the end and gets there when the printer says that the change is done. ----
  const TRAVEL = 6000, SHORT = .93, fill = [null, null, null, null];
  const goal = h => !h || !h.color ? 0 : h.op === "unloading" ? 1 - SHORT : h.op ? SHORT : 1;
  function flow(dt) {
    let on = false;
    heads.forEach((h, i) => {
      const d = data.heads[i], want = goal(d); let f = fill[i];
      if (f === null) f = d && d.op ? (d.op === "unloading" ? 1 : 0) : want;                                     // first sight of this head
      if (!d || !d.color || still.matches) f = want; else if (f !== want) { const s = dt / (d.op ? TRAVEL : 500); f = f < want ? Math.min(want, f + s) : Math.max(want, f - s); }
      if (f !== want) on = true; if (f === fill[i] && f === 1) return; fill[i] = f; pour(i);
    });
    return on;
  }
  function pour(i) {
    const f = fill[i], t = tubes.find(t => t.i === i && t.fed); if (!t || f === null) return; const [, , a, m] = t.p;
    if (f >= 1) { a.style.strokeDasharray = m.style.strokeDasharray = ""; return; }
    const l = a.getTotalLength(), n = Math.max(0, Math.floor(l * f / 26) - 1);                                    // the moving marks end before the tip
    a.style.strokeDasharray = `${l * f} ${l + 9}`; m.style.strokeDasharray = n ? "9 17 ".repeat(n) + `0 ${l * 2}` : `0 ${l * 2}`;
  }

  // ---- gantry: the carriage fetches the head in use, prints with it and brings it back ----
  const g = {x: CAR.park, y: CAR.rest, held: -1, plan: [], want: -1, t: 0};
  function place() {
    rods.style.transform = gantry.style.transform = `translateY(${pc(g.y, H)})`; hold.style.transform = `translateX(${(g.x - CAR.w / 2) / CAR.w * 100}%)`;
    heads.forEach((h, i) => {
      const a = i === g.held, x = a ? g.x - HEAD.x[i] : 0, y = a ? g.y : 0;
      if (x === h.x && y === h.y && a === h.a) return; h.x = x; h.y = y; h.a = a;
      h.b.style.transform = `translate(${x / HEAD.w * 100}%, ${y / HEAD.h * 100}%)`; h.b.classList.toggle("held", a); bend(i);
    });
  }
  const move = (x, y, ms, then) => g.plan.push({x, y, ms, then});
  function plan() {
    if (g.want === g.held && (g.want >= 0 || g.x === CAR.park)) return;
    g.plan = [];
    if (g.held >= 0) { const o = HEAD.x[g.held]; move(o, CAR.out, 520); move(o, 0, 360, () => { g.held = -1; }); move(o, CAR.rest, 300); }
    if (g.want >= 0) { const n = HEAD.x[g.want], w = g.want; move(n, CAR.rest, 620); move(n, 0, 340, () => { g.held = w; }); move(n, CAR.out, 420); }
    else move(CAR.park, CAR.rest, 760);
    if (still.matches) { const l = g.plan[g.plan.length - 1]; g.plan = []; g.held = g.want; g.x = l.x; g.y = l.y; place(); }
  }

  // ---- clock: runs only while something moves ----
  let raf = 0, last = 0, seen = true, from = null;
  let pouring = false;
  const busy = () => pouring || g.plan.length || feed !== null || (data && data.heads.some(h => h.op)) || (data && data.printing && g.held >= 0);
  function frame(now) {
    raf = 0; if (!data) return; const dt = Math.min(50, now - (last || now)); last = now;
    if (g.plan.length) {
      const s = g.plan[0]; if (!from) from = {x: g.x, y: g.y, t: 0}; from.t += dt; const k = Math.min(1, from.t / s.ms), e = ease(k);
      g.x = from.x + (s.x - from.x) * e; g.y = from.y + (s.y - from.y) * e;
      if (k === 1) { g.plan.shift(); from = null; if (s.then) s.then(); }
      place();
    } else if (data.printing && g.held >= 0) { g.t += dt / 1000; g.x = R / 2 + 112 * Math.sin(g.t * 1.7) * (.72 + .28 * Math.sin(g.t * .37)); g.y += (CAR.out - 5 + 5 * Math.sin(g.t * 1.1) - g.y) * .06; place(); }
    pouring = flow(dt);
    units.forEach((u, a) => u.spools.forEach((sp, s) => { if (sp.on) { sp.shift += sp.dir * dt / (sp.dir > 0 && !sp.fast ? 5200 : 1500); paint(sp, s); } }));
    if (busy() && seen && !still.matches) raf = requestAnimationFrame(frame); else last = 0;
  }
  const run = () => { if (!raf && seen && busy() && !still.matches) raf = requestAnimationFrame(frame); };
  const io = new IntersectionObserver(e => { seen = e[0].isIntersecting; run(); }); io.observe(root);

  function update(d) {
    const first = !data, n = Math.max(1, Math.min(4, d.aces.length)), key = n + (n === 1 && narrow() ? "n" : ""), again = key !== made;
    data = d; if (again) { made = key; layout(n); if (!first && on) on(); }
    feed = null;
    d.aces.forEach((a, i) => {
      const u = units[i]; if (!u) return; u.box.classList.toggle("off", a.offline); u.box.classList.toggle("dry", a.drying);
      u.spools.forEach((sp, s) => {
        const x = a.slots[s] || {empty: true}, key = "s" + a.idx + "_" + x.idx, h = d.heads.find(t => t.from === key && t.op), prints = d.printing && a.feed === x.idx && x.idx != null;
        const go = !!h || prints, col = x.empty ? "" : x.color || "#8d8d8b"; if (prints && (feed === null || a.active)) feed = key;
        sp.fast = !!h; sp.dir = h && h.op === "unloading" ? -1 : 1;
        if (col !== sp.col || go !== sp.on || again) { sp.col = col; sp.on = go; paint(sp, s); }
        sp.led.className = "rg-led" + (x.empty ? "" : a.offline ? "" : go ? " go" : " on");
      });
    });
    drawTubes();
    // the head in use: the printer says which one is active; an older server does not, then the spool that is being pushed tells it
    let want = -1;
    if (d.printing) want = d.heads[d.head] ? d.head : d.heads.findIndex(t => t.from && t.from === feed);
    const inUse = want; if (want < 0) want = d.heads.findIndex(t => t.op);
    dots.forEach((e, i) => { e.style.background = (d.heads[i] || {}).color || "#3a3d3f"; });
    heads.forEach((h, i) => {
      const t = d.heads[i]; h.b.style.display = t ? "" : "none"; if (!t) return;
      h.b.classList.toggle("off", !!t.offline); h.b.classList.toggle("fail", !!t.fail); h.b.classList.toggle("hotnow", !!t.op || i === inUse);
    });
    if (d.printing && want < 0) want = g.held;                       // between two swaps the carriage keeps its head
    if (want !== g.want || first) { g.want = want; if (first && want < 0) place(); else { from = null; plan(); } }
    job.style.display = d.printing || d.paused ? "" : "none"; job.style.setProperty("--c", (d.heads[want] || {}).color || "#b9b9b6"); jobFill.style.height = Math.max(4, d.progress || 0) + "%";
    place(); pouring = flow(0); run();
  }
  const ro = new ResizeObserver(() => { if (data && units.length === 1 && made !== "1" + (narrow() ? "n" : "")) update(data); else if (data && on) on(); }); ro.observe(root);
  // a little depth when the mouse moves over the picture
  root.addEventListener("pointermove", e => {
    if (touch.matches || still.matches) return; const r = root.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
    rig.style.setProperty("--px", x.toFixed(3)); rig.style.setProperty("--py", y.toFixed(3));
  });
  root.addEventListener("pointerleave", () => { rig.style.setProperty("--px", 0); rig.style.setProperty("--py", 0); });
  return {update, destroy() { cancelAnimationFrame(raf); io.disconnect(); ro.disconnect(); root.textContent = ""; },
    // where the buttons and names of the page go, in percent of the picture: s<unit>_<slot>, u<unit> (whole unit), n<unit> (its name), h<head>
    spots() {
      const o = {}; if (!data) return o; const k = (x, y, w, h) => ({left: pc(x), top: pc(y, H), width: pc(w), height: pc(h, H)}), f = W / UNIT.px[0], q = UNIT.names;
      data.aces.forEach((a, i) => {
        const u = units[i]; if (!u) return; o["u" + a.idx] = k(u.x, u.y, W, u.h); o["n" + a.idx] = k(u.x, u.y + UNIT.tag.y * f, W, UNIT.tag.h * f);
        a.slots.forEach((s, j) => { o["s" + a.idx + "_" + s.idx] = k(u.x + (q.x[j] - q.w / 2) * f, u.y + q.y * f, q.w * f, q.h * f); });
      });
      heads.forEach((h, i) => { o["h" + i] = k(HEAD.x[i] - HEAD.label[0] / 2, B + HEAD.y, HEAD.label[0], HEAD.label[1] + HEAD.label[2] - HEAD.y); }); return o;
    },
    ratio: () => R / H,
    slotPx: () => root.clientWidth * W * UNIT.names.w / UNIT.px[0] / R,  // how wide the button of one slot is on this screen
    info: () => ({raf: !!raf, held: g.held, want: g.want, x: g.x, y: g.y, H, steps: g.plan.length})};
}

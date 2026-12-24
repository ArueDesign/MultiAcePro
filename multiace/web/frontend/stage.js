// Live picture of the machine: the ACE 2 Pro on top, its four spools, the tubes and the toolheads of the U1.
// Real product photos, moved with transforms only. createStage(root, on) -> {update, tick, destroy}
const NS = "http://www.w3.org/2000/svg", R = 1000;                 // the drawing is 1000 units wide
const ACE = {w: 610, ar: 706 / 1090}, GAP = 40;
const BOX = [[104, 120, 189, 282], [332, 120, 181, 282], [574, 120, 176, 282], [804, 120, 182, 282]]; // spool boxes in ace.webp pixels
const HEAD = {w: 104, h: 190, y: 116, x: [275, 425, 575, 725]}, PARK = 846;
const el = (t, c, p) => { const e = document.createElement(t); if (c) e.className = c; if (p) p.appendChild(e); return e; };
const sv = (t, a, p) => { const e = document.createElementNS(NS, t); for (const k in a) e.setAttribute(k, a[k]); if (p) p.appendChild(e); return e; };
const img = (n, c, p) => { const e = el("img", c, p); e.src = "img/" + n + ".webp"; e.alt = ""; e.draggable = false; e.decoding = "async"; return e; };
const pic = n => new Promise((ok, no) => { const i = new Image(); i.onload = () => ok(i); i.onerror = no; i.src = "img/" + n + ".webp"; });
const ease = t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
const rgb = h => { const m = /^#?([0-9a-f]{6})/i.exec(h || ""); return m ? [0, 2, 4].map(i => Math.max(30, parseInt(m[1].substr(i, 2), 16))) : null; };

export async function createStage(root, on) {
  const light = await Promise.all([1, 2, 3, 4].map(n => pic("spool" + n)));
  const still = matchMedia("(prefers-reduced-motion: reduce)"), touch = matchMedia("(hover: none)");
  root.textContent = "";
  const rig = el("div", "rg", root), back = el("div", "rg-l rg-back", rig), top = el("div", "rg-l rg-top", rig);
  let aceH = ACE.w * ACE.ar, B = aceH + GAP, H = B + 461, units = [], heads = [], data = null, tubes = [], feed = null;

  // ---- printer ----
  const floor = el("i", "rg-floor", back);
  const riser = el("i", "rg-riser", back);
  const body = img("body", "rg-body", back);
  const wires = sv("svg", {class: "rg-l rg-wires", viewBox: `0 0 ${R} ${H}`, "aria-hidden": "true"}, rig);
  const rim = img("body", "rg-body rg-rim", rig);                   // the top edge again, in front of the tubes
  const deck = el("div", "rg-l rg-deck", rig), gantry = el("div", "rg-l rg-gantry", rig);
  const rodA = el("i", "rg-rod", gantry), rodB = el("i", "rg-rod", gantry), hold = el("div", "rg-hold", gantry);
  const car = img("carriage", "rg-car", hold), job = el("div", "rg-job", deck), jobFill = el("i", "", job);
  for (let i = 0; i < 4; i++) {
    const b = el("div", "rg-head", deck); b.dataset.k = "h" + i;
    const im = img("head", "", b), fit = el("i", "rg-fit", b), hot = el("i", "rg-hot", b);
    heads.push({b, im, fit, hot, x: 0, y: 0});
  }
  const pc = (v, of = R) => (v / of * 100).toFixed(3) + "%";
  function put(e, x, y, w, h) { e.style.left = pc(x); e.style.top = pc(y, H); if (w != null) e.style.width = pc(w); if (h != null) e.style.height = pc(h, H); }

  // ---- layout; runs again when a unit is added or removed ----
  function layout(n) {
    const w = n > 1 ? Math.min(ACE.w, (R - 24 * (n - 1)) / n) : ACE.w;
    aceH = w * ACE.ar; B = aceH + GAP; H = B + 461;
    rig.style.setProperty("--ar", R / H); wires.setAttribute("viewBox", `0 0 ${R} ${H}`);
    put(body, 0, B, R, 461); put(floor, -30, B + 424, R + 60, 60); put(riser, 270, aceH - 16, 460, GAP + 22);
    put(rodA, 78, B + HEAD.y + 72, 844, 9); put(rodB, 78, B + HEAD.y + 138, 844, 9); put(rim, 0, B, R, 461);
    put(hold, 0, B + HEAD.y - 6, 91, 188); put(job, 440, B + 312, 120, 34);
    heads.forEach((h, i) => { put(h.b, HEAD.x[i] - 47, B + HEAD.y, HEAD.w, HEAD.h); });
    units.forEach(u => u.box.remove()); units = [];
    const x0 = (R - (w * n + 24 * (n - 1))) / 2;
    for (let a = 0; a < n; a++) {
      const box = el("div", "rg-ace", top), x = x0 + a * (w + 24); put(box, x, 0, w, aceH); img("ace", "rg-ace-i", box);
      const heat = el("i", "rg-heat", box), spools = BOX.map((q, s) => {
        const c = el("canvas", "rg-spool", box); c.width = q[2]; c.height = q[3];
        c.style.left = q[0] / 10.9 + "%"; c.style.top = q[1] / 7.06 + "%"; c.style.width = q[2] / 10.9 + "%"; c.style.height = q[3] / 7.06 + "%";
        const led = el("i", "rg-led", box); led.style.left = [185, 425, 667, 908][s] / 10.9 + "%";
        return {c, led, x: x + w * (q[0] + q[2] / 2) / 1090, col: "", on: false, shift: 0};
      });
      units.push({box, heat, spools});
    }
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
  function drawTubes() {
    wires.textContent = ""; tubes = [];
    heads.forEach((h, i) => {
      const d = data.heads[i] || {}, m = /^s(\d+)_(\d+)$/.exec(d.from || ""), ai = m ? data.aces.findIndex(a => a.idx === +m[1]) : -1, si = m && ai >= 0 ? data.aces[ai].slots.findIndex(s => s.idx === +m[2]) : -1;
      const src = ai >= 0 && units[ai] && units[ai].spools[si], x = src ? src.x : HEAD.x[i], g = sv("g", {class: "tb" + (d.offline ? " off" : "")}, wires);
      const p = ["tb-a", "tb-b", "tb-f", "tb-m", "tb-s"].map(c => sv("path", {class: c}, g)); p[2].style.stroke = p[3].style.stroke = d.color || "transparent";
      g.classList.toggle("empty", !d.color); g.classList.toggle("fail", !!d.fail); g.classList.toggle("run", !!d.op);
      tubes.push({p, x, i, src}); bend(i);
    });
  }
  function bend(i) { const t = tubes[i], h = heads[i]; if (!t) return; const d = route(t.x, aceH - 12, HEAD.x[i] + h.x, B + HEAD.y + h.y - 6); t.p.forEach(e => e.setAttribute("d", d)); }

  // ---- gantry: the carriage fetches the head in use, prints with it and brings it back ----
  const g = {x: PARK, y: 20, held: -1, plan: [], want: -1, t: 0};
  function place() {
    gantry.style.transform = `translateY(${pc(g.y, H)})`; hold.style.transform = `translateX(${(g.x - 45.5) / 91 * 100}%)`;
    heads.forEach((h, i) => {
      const a = i === g.held, x = a ? g.x - HEAD.x[i] : 0, y = a ? g.y : 0;
      if (x === h.x && y === h.y && a === h.a) return; h.x = x; h.y = y; h.a = a;
      h.b.style.transform = `translate(${x / HEAD.w * 100}%, ${y / HEAD.h * 100}%)`; h.b.classList.toggle("held", a); bend(i);
    });
  }
  const move = (x, y, ms, then) => g.plan.push({x, y, ms, then});
  function plan() {
    if (g.want === g.held && (g.want >= 0 || g.x === PARK)) return;
    g.plan = [];
    if (g.held >= 0) { const o = HEAD.x[g.held]; move(o, 48, 520); move(o, 0, 360, () => { g.held = -1; }); move(o, 26, 300); }
    if (g.want >= 0) { const n = HEAD.x[g.want], w = g.want; move(n, 26, 620); move(n, 0, 340, () => { g.held = w; }); move(n, 48, 420); }
    else move(PARK, 20, 760);
    if (still.matches) { const l = g.plan[g.plan.length - 1]; g.plan = []; g.held = g.want; g.x = l.x; g.y = l.y; place(); }
  }

  // ---- clock: runs only while something moves ----
  let raf = 0, last = 0, seen = true, from = null;
  const busy = () => g.plan.length || feed !== null || (data && data.heads.some(h => h.op)) || (data && data.printing && g.held >= 0);
  function frame(now) {
    raf = 0; if (!data) return; const dt = Math.min(50, now - (last || now)); last = now;
    if (g.plan.length) {
      const s = g.plan[0]; if (!from) from = {x: g.x, y: g.y, t: 0}; from.t += dt; const k = Math.min(1, from.t / s.ms), e = ease(k);
      g.x = from.x + (s.x - from.x) * e; g.y = from.y + (s.y - from.y) * e;
      if (k === 1) { g.plan.shift(); from = null; if (s.then) s.then(); }
      place();
    } else if (data.printing && g.held >= 0) { g.t += dt / 1000; g.x = 500 + 52 * Math.sin(g.t * 2.1) * (.72 + .28 * Math.sin(g.t * .37)); g.y += (36 - .3 * (data.progress || 0) - g.y) * .06; place(); }
    units.forEach((u, a) => u.spools.forEach((sp, s) => { if (sp.on) { sp.shift += sp.dir * dt / (sp.dir > 0 && !sp.fast ? 5200 : 1500); paint(sp, s); } }));
    if (busy() && seen && !still.matches) raf = requestAnimationFrame(frame); else last = 0;
  }
  const run = () => { if (!raf && seen && busy() && !still.matches) raf = requestAnimationFrame(frame); };
  const io = new IntersectionObserver(e => { seen = e[0].isIntersecting; run(); }); io.observe(root);

  function update(d) {
    const first = !data, n = Math.max(1, d.aces.length); data = d; if (units.length !== n || first) layout(n);
    feed = null;
    d.aces.forEach((a, i) => {
      const u = units[i]; u.box.classList.toggle("off", a.offline); u.box.classList.toggle("dry", a.drying);
      u.spools.forEach((sp, s) => {
        const x = a.slots[s] || {empty: true}, key = "s" + a.idx + "_" + x.idx, h = d.heads.find(t => t.from === key && t.op), prints = d.printing && a.feed === x.idx && x.idx != null;
        const on = !!h || prints, col = x.empty ? "" : x.color || "#8d8d8b"; if (prints) feed = key;
        sp.fast = !!h; sp.dir = h && h.op === "unloading" ? -1 : 1;
        if (col !== sp.col || on !== sp.on || first) { sp.col = col; sp.on = on; paint(sp, s); }
        sp.led.className = "rg-led" + (x.empty ? "" : on ? " go" : " on"); sp.led.style.left = [185, 425, 667, 908][s] / 10.9 + "%";
      });
    });
    drawTubes();
    let want = -1;
    heads.forEach((h, i) => {
      const t = d.heads[i]; h.b.style.display = t ? "" : "none"; if (!t) return;
      h.b.classList.toggle("off", !!t.offline); h.b.classList.toggle("fail", !!t.fail); h.b.classList.toggle("hotnow", !!t.op || (d.printing && t.from && t.from === feed));
      if (t.op || (d.printing && t.from && t.from === feed)) want = i;
    });
    if (d.printing && want < 0) want = g.held;                       // between two swaps the carriage keeps its head
    if (want !== g.want || first) { g.want = want; if (first && want < 0) place(); else { from = null; plan(); } }
    job.style.display = d.printing || d.paused ? "" : "none"; job.style.setProperty("--c", (d.heads[want] || {}).color || "#b9b9b6"); jobFill.style.transform = `scaleY(${Math.max(.04, (d.progress || 0) / 100)})`;
    place(); run();
  }
  // a little depth when the mouse moves over the picture
  root.addEventListener("pointermove", e => {
    if (touch.matches || still.matches) return; const r = root.getBoundingClientRect(), x = (e.clientX - r.left) / r.width - .5, y = (e.clientY - r.top) / r.height - .5;
    rig.style.setProperty("--px", x.toFixed(3)); rig.style.setProperty("--py", y.toFixed(3));
  });
  root.addEventListener("pointerleave", () => { rig.style.setProperty("--px", 0); rig.style.setProperty("--py", 0); });
  return {update, destroy() { cancelAnimationFrame(raf); io.disconnect(); root.textContent = ""; },
    // where the buttons and names of the page go, in percent of the picture
    spots() {
      const o = {}; if (!data) return o; const k = (x, y, w, h) => ({left: pc(x), top: pc(y, H), width: pc(w), height: pc(h, H)});
      data.aces.forEach((a, i) => { const b = units[i], w = parseFloat(b.box.style.width) * 10, x0 = parseFloat(b.box.style.left) * 10; a.slots.forEach((s, j) => { const c = [198, 424, 662, 894][j]; o["s" + a.idx + "_" + s.idx] = k(x0 + w * (c - 113) / 1090, aceH * .16, w * 226 / 1090, aceH * .7); }); });
      heads.forEach((h, i) => { o["h" + i] = k(HEAD.x[i] - 72, B + HEAD.y - 12, 144, 320); }); return o;
    },
    info: () => ({raf: !!raf, held: g.held, want: g.want, x: g.x, y: g.y, H, steps: g.plan.length})};
}

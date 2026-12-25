// Tags of the MultiAce Pro page: new-tag notice, set-up window, tag codes of a spool, tag formats.
// Loaded before app.js; app.js installs it. The page's own state and helpers are reached through `root`.
(function () {
  "use strict";
  const API = (/^\/multiace(pro)?(?=\/|$)/.exec(location.pathname) || [""])[0] + "/api";
  const REPO = window.$ma.links.repo, GUIDE = REPO + "/blob/main/docs/ADD-A-TAG.md";
  const LATER = "multiace.tagsLater", MAX_FILE = 32 * 1024;
  let root = null;
  const t = (k, p) => root ? root.t(k.includes(".") ? k : "ui.tags." + k, p) : "";

  function stored() { try { const v = JSON.parse(localStorage.getItem(LATER)); return Array.isArray(v) ? v : []; } catch (e) { return []; } }
  const T = Vue.reactive({win: null, later: stored(), formats: null, captures: [], first: "", fmtError: "", libTotal: null, toast: ""});

  // ---- small helpers ----
  const uidKey = (u) => String(u || "").replace(/[^0-9a-z]/gi, "").toUpperCase();
  const codes = (sp) => String((sp && sp.sku) || "").split(",").map(c => c.trim()).filter(Boolean);
  const hex6 = (c) => { const m = /^#?([0-9a-f]{6})/i.exec(String(c || "").trim()); return m ? "#" + m[1].toLowerCase() : ""; };
  const colorList = (o) => { const l = ((o && o.colors) || []).map(hex6).filter(Boolean); return l.length ? l : o && hex6(o.color) ? [hex6(o.color)] : []; };
  const num = (v) => v === "" || v === null || v === undefined || isNaN(Number(v)) ? "" : Number(v);
  const slotName = (a, s) => t("slot_name", {ace: root.dispIdx(a), slot: root.dispIdx(s)});
  const range = (a, b, unit) => a || b ? [...new Set([a, b].filter(Boolean))].join("–") + unit : "";

  // Only spools of the list in use: with Spoolman an old local spool does not hold a tag, as in Klipper.
  function holder(uid) {
    const want = uidKey(uid);
    return want ? Object.values(root.state.spools || {}).filter(root.spoolWorldOk).find(sp => codes(sp).some(c => uidKey(c) === want)) || null : null;
  }
  // A swatch with several colours is split into equal parts.
  function split(list) {
    if (!list || list.length < 2) return "";
    return "linear-gradient(90deg," + list.map((c, i) => c + " " + 100 * i / list.length + "% " + 100 * (i + 1) / list.length + "%").join(",") + ")";
  }
  const swatch = (list) => list && list.length ? {background: split(list) || list[0]} : {};

  let toastTimer = 0;
  function toast(msg) { T.toast = msg; clearTimeout(toastTimer); toastTimer = setTimeout(() => { T.toast = ""; }, 6000); }

  // The server says what is wrong in English and gives a code for the usual things: those have a text in every language.
  const problemTexts = (o) => ((o && o.problems) || []).map((p, i) => {
    const c = ((o && o.problem_codes) || [])[i], k = c ? "ui.tags.p_" + c.code : "", s = k ? root.t(k, c.values) : "";
    return s && s !== k ? s : String(p);
  });

  // One request. Problems of a format come as a list, everything else as one sentence.
  async function call(method, path, body) {
    try {
      const r = await fetch(API + path, body === undefined ? {method} : {method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
      const j = await r.json().catch(() => ({})), d = j && j.detail;
      if (path.startsWith("/spoolman/")) { if (r.ok) root.smPing = true; else if (r.status === 502) root.smPing = false; }
      if (r.ok) return {ok: true, status: r.status, data: j, error: "", problems: []};
      const problems = d && Array.isArray(d.problems) ? problemTexts(d) : [];
      return {ok: false, status: r.status, data: j, problems, code: ((d && d.problem_codes && d.problem_codes[0]) || {}).code || "", error: problems[0] || (typeof d === "string" ? root.macroErrorText(d) : t("failed", {code: r.status}))};
    } catch (e) { return {ok: false, status: 0, data: {}, problems: [], error: t("no_answer")}; }
  }
  const macro = (name, args) => call("POST", "/macro", {name, args});
  // Spoolman has the tag on another spool: move it? `r` is the refusal of the server.
  const taken = (r) => !r.ok && /^taken(_archived)?$/.test(r.code);
  const askMove = (msg, to) => root.askYesNo(t("move_title"), root.tHtml("ui.tags.move_sm", {msg, to}), t("move"));
  // After a change of a Bambu Lab roll of which only one card was read: what may be the other one.
  const leftNote = (r) => { const l = r.ok && r.data.spoolman && r.data.spoolman.left; if (l && l.length) root.tell("Spoolman", root.tHtml("ui.tags.left_tags", {codes: l.join(", ")})); };

  // What the tag itself says; a label set by hand or a spool's data is not tag data.
  function tagData(slot) {
    if (!slot) return {};
    const r = slot.rfid === 2 && slot.ident_src !== "spool" ? slot.rfid_data || {} : {}, i = slot.tag_info || {};
    const o = Object.assign({}, i);
    for (const k of ["material", "brand", "subtype", "color"]) o[k] = i[k] || r[k] || "";
    return o;
  }
  const format = (slot) => (slot.tag_info && slot.tag_info.format_name) || (!slot.tag_format || slot.tag_format === "unknown" ? t("unknown_fmt") : root.tagFormatLabel(slot.tag_format));
  // "PLA PLA+" says the material twice.
  const facts = (d) => [d.brand, d.material && String(d.subtype || "").toUpperCase().startsWith(d.material.toUpperCase()) ? "" : d.material, d.subtype].filter(Boolean).join(" ");
  const cleanCode = (c) => { c = String(c || "").trim().replace(/^#+/, "").trim(); return /^[0-9a-f]{2}(:[0-9a-f]{2})+$/i.test(c) ? c.replace(/:/g, "").toUpperCase() : c; };
  const findSlot = (a, s) => { const u = (root.state.aces || []).find(x => x.idx === a); return u ? (u.slots || []).find(x => x.idx === s) || null : null; };
  // The card number at the place a window was opened for. When it changes, another roll is there: nothing may be saved for it.
  const uidAt = (w) => w.ace !== undefined ? (findSlot(w.ace, w.slot) || {}).uid || "" : w.head !== undefined ? (root.state.head_tag_uid || {})[String(w.head)] || "" : "";
  const placed = (w) => w.ace !== undefined || w.head !== undefined;
  const swapped = (w) => placed(w) && uidKey(uidAt(w)) !== uidKey(w.uid);
  function unlinked(ace, slot) {
    return !!root && ace.connected !== false && slot.state !== "empty" && !!slot.uid
      && !(root.state.spool_binding || {})[ace.idx + "_" + slot.idx] && !holder(slot.uid);
  }
  // While Spoolman does not answer nobody can say that a tag is new.
  const smDown = () => root.spoolmanConnected && root.smPing === false;
  const smCheck = () => { if (root.spoolmanConnected) root.spoolmanPing({quiet: true}); };
  function newTags() {
    const out = [];
    for (const a of (root && root.state.aces) || []) for (const s of a.slots || [])
      if (unlinked(a, s) && !T.later.includes(uidKey(s.uid))) out.push({key: a.idx + "_" + s.idx, ace: a.idx, slot: s.idx, s, d: tagData(s)});
    return out;
  }
  function later(uids) {
    T.later = [...new Set([...T.later, ...uids.map(uidKey)])].slice(-200);
    try { localStorage.setItem(LATER, JSON.stringify(T.later)); } catch (e) {}
  }
  const spoolColors = (sp) => {
    const own = colorList(sp); if (own.length > 1) return own;
    const m = /^(\d+)_(\d+)$/.exec(root.spoolSlotKey(sp)), s = m && findSlot(+m[1], +m[2]), l = s && holder(s.uid) === sp ? colorList(s.tag_info) : [];
    return l.length > 1 && (!own.length || l[0] === own[0]) ? l : own;
  };
  const slotColors = (a, s) => { const sp = root && root.spoolForSlot(a, s.idx), l = sp ? spoolColors(sp) : colorList(s.tag_info); return l.length > 1 && (!s.color || l[0] === hex6(s.color)) ? l : []; };

  function save(name, text, type) {
    const a = document.createElement("a"), u = URL.createObjectURL(new Blob([text], {type: type || "application/json"}));
    a.href = u; a.download = name; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 1000);
  }
  // Some makers also write the card number into the data: it is replaced by zeros of the same length.
  function withoutUid(hex, uid) {
    const u = uidKey(uid); if (u.length < 8) return hex;
    const ascii = (x) => [...x].map(c => c.charCodeAt(0).toString(16).padStart(2, "0")).join("").toUpperCase();
    let h = hex.toUpperCase();
    for (const [find, zero] of [[u, "0".repeat(u.length)], [ascii(u), "30".repeat(u.length)], [ascii(u.toLowerCase()), "30".repeat(u.length)]]) h = h.split(find).join(zero);
    return h;
  }
  // Short objects stay on one line, as in the supplied files.
  function pretty(v, ind) {
    const flat = (x) => Array.isArray(x) ? "[" + x.map(flat).join(", ") + "]" : x && typeof x === "object" ? "{" + Object.entries(x).map(([k, y]) => JSON.stringify(k) + ": " + flat(y)).join(", ") + "}" : JSON.stringify(x);
    const one = flat(v); if (!v || typeof v !== "object" || (ind && one.length + ind.length < 64)) return one;
    const next = (ind || "") + "  ", list = Array.isArray(v), rows = list ? v.map(x => next + pretty(x, next)) : Object.entries(v).map(([k, x]) => next + JSON.stringify(k) + ": " + pretty(x, next));
    return (list ? "[" : "{") + "\n" + rows.join(",\n") + "\n" + (ind || "") + (list ? "]" : "}");
  }
  async function download(ace, slot, withUid) {
    const r = await call("GET", "/tags/capture?ace=" + ace + "&slot=" + slot);
    if (!r.ok) return r.status === 404 ? t("no_capture") : r.error;
    const c = r.data, out = {source: "MultiAce Pro " + (root.version || ""), kind: c.kind, format: c.format || "unknown", first_page: c.first_page, hex: withUid ? c.hex : withoutUid(c.hex || "", c.uid)};
    if (withUid) out.uid = c.uid;
    save("tag-data-" + String(out.format).replace(/[^\w-]+/g, "-") + ".json", JSON.stringify(out, null, 2) + "\n");
    return "";
  }

  // ---- windows: opening ----
  const FIELDS = ["label", "brand", "material", "subtype", "color", "weight", "min_temp", "max_temp", "bed_min_temp", "bed_max_temp"];
  function form(kind, title, target, src, origin) {
    const f = {}, from = {};
    for (const k of FIELDS) {
      const v = k === "color" ? hex6(src.color) || colorList(src)[0] || "" : k === "weight" ? num(src.weight_g) : /temp/.test(k) ? num(src[k]) || "" : String(src[k] || "");
      f[k] = v; from[k] = v === "" ? "" : origin;
    }
    return Object.assign({kind, title, f, from, colors: colorList(src).length > 1 ? colorList(src) : [], extra: {diameter_mm: num(src.diameter_mm), density: num(src.density), full: num(src.weight_g)}, askDensity: false, askFull: false, touched: false,
      lib: {q: "", rows: [], total: null, busy: false, error: "", pick: ""}, errors: {}, error: "", busy: false, note: "", withUid: false}, target);
  }
  function setup(o) {
    const s = o.ace !== undefined ? findSlot(o.ace, o.slot) : null, d = tagData(s), head = o.head !== undefined;
    const uid = uidAt(o);
    const code = s && s.rfid_data && uidKey(s.rfid_data.sku) !== uidKey(uid) ? s.rfid_data.sku || "" : head && !uid ? (root.state.head_tag_seen || {})[String(o.head)] || "" : "";
    const w = form("setup", t(s || head ? "setup" : "new_title"), {ace: o.ace, slot: o.slot, head: o.head, uid, code, tag: s && s.uid ? {fmt: format(s), d} : null, from_el: o.from_el}, d, "tag");
    // The slot window hands over what the user chose there.
    for (const [k, v] of Object.entries(o.known || {})) if (v !== "" && v !== null && w.f[k] === "") { w.f[k] = k === "color" ? hex6(v) : v; w.from[k] = "user"; }
    w.lib.q = [w.f.brand, w.f.material].filter(Boolean).join(" ");
    T.win = w; smCheck();
  }
  function edit(sp) {
    const w = form("setup", t("edit_title"), {id: sp.id, tag: null, uid: "", code: ""}, Object.assign({}, sp, {brand: sp.vendor}), "user");
    w.f.weight = sp.weight_g === undefined || sp.weight_g === null ? "" : Math.round(sp.weight_g); w.was = w.f.weight;
    T.win = w;
  }
  const assign = (ace, slot, from_el) => { T.win = {kind: "assign", ace, slot, uid: uidAt({ace, slot}), from_el, q: "", pick: null, sm: [], smError: "", busy: false, error: ""}; smCheck(); };
  const addTag = (sp) => { T.win = {kind: "add", id: sp.id, pick: "", code: "", busy: false, error: ""}; };
  function openFormat(o) {
    T.win = Object.assign({kind: "format", id: "", source: "new", text: "", was: "", problems: [], error: "", note: "", busy: false, template: "",
      test: {src: T.first || "hex", hex: "", busy: false, result: null, error: "", dump: null}}, o);
  }
  async function loadFormats() {
    const r = await call("GET", "/tag-formats");
    T.fmtError = r.ok ? "" : r.status === 404 ? t("fmt_old") : r.error;
    if (r.ok) { T.formats = r.data.formats || []; T.captures = r.data.capture_slots || []; T.first = r.data.capture_first || T.captures[0] || ""; }
  }
  const captureName = (k) => { const [a, s] = k.split(":").map(Number); return slotName(a, s); };

  // A label left from an earlier spool would hide the spool that was just linked.
  async function dropLabel(ace, slot) {
    const s = findSlot(ace, slot); if (!s || s.source !== "override") return;
    await call("DELETE", "/slot-override/" + ace + "/" + slot); await macro("MULTIACE_REFRESH_OVERRIDES", {});
  }

  // ---- shared parts ----
  const base = {computed: {root() { return this.$root; }}, methods: {t, swatch, colorList, slotName, range}};
  const ICON = (n) => `<svg class="ma-i" aria-hidden="true"><use href="#i-${n}"></use></svg>`;

  // The frame of a window: title, close button, scrolling body, foot. Keeps the keyboard inside and gives it back.
  const MaWin = {
    props: {title: String, sub: String, wide: Boolean, guard: Function}, emits: ["close"], mixins: [base],
    data: () => ({id: "mt" + Math.random().toString(36).slice(2, 8)}),
    mounted() { this.back = document.activeElement; this.from = T.win && T.win.from_el; this.$refs.box.focus({preventScroll: true}); document.addEventListener("keydown", this.key, true); document.documentElement.classList.add("mt-open"); },
    unmounted() { document.removeEventListener("keydown", this.key, true); document.documentElement.classList.remove("mt-open"); const x = [this.back, this.from].find(e => e && e.isConnected && e !== document.body); if (x) x.focus({preventScroll: true}); },
    methods: {
      async close() { if (!this.guard || await this.guard()) this.$emit("close"); },
      key(e) {
        if (this.$root.confirmDialog.show) return;
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); return this.close(); }
        if (e.key !== "Tab") return;
        const l = [...this.$refs.box.querySelectorAll("button,a[href],input,select,textarea,summary,[tabindex='0']")].filter(x => !x.disabled && x.tabIndex >= 0 && x.offsetParent), a = document.activeElement;
        if (!l.length) return;
        const out = !this.$refs.box.contains(a) || a === this.$refs.box;
        if (e.shiftKey && (out || a === l[0])) { e.preventDefault(); l[l.length - 1].focus(); } else if (!e.shiftKey && (a === l[l.length - 1] || !this.$refs.box.contains(a))) { e.preventDefault(); l[0].focus(); }
      },
    },
    template: `<div class="overlay mt-overlay" @mousedown.self="close"><div ref="box" class="dialog mt-win" :class="{wide}" role="dialog" aria-modal="true" :aria-labelledby="id" tabindex="-1">
      <header class="mt-head"><div><h2 :id="id">{{ title }}</h2><p v-if="sub">{{ sub }}</p></div><button type="button" class="nt-dlg-x" :aria-label="t('ui.common.cancel')" :title="t('ui.common.cancel')" @click="close">${ICON("close")}</button></header>
      <div class="mt-body"><slot></slot></div><footer class="mt-foot"><slot name="foot"></slot></footer></div></div>`,
  };

  // Notice on the dashboard: one row for each new tag.
  const MaTagNotice = {
    mixins: [base], data: () => ({all: false}),
    computed: {rows: () => newTags(), smDown, seen() { return this.rows.map(r => r.s.uid).join(); }},
    watch: {seen(now, old) { const had = old.split(","); if (now && now.split(",").some(u => !had.includes(u))) smCheck(); }},
    methods: {format, facts, setup, assign, later, hideAll() { later(this.rows.map(r => r.s.uid)); }},
    template: `<section v-if="rows.length" class="mt-notice" aria-labelledby="mt-notice-t">
      <div class="mt-notice-h">${ICON("tag")}<h2 id="mt-notice-t">{{ rows.length > 1 ? t('notice_many', {n: rows.length}) : t('notice_one') }}</h2>
        <button v-if="rows.length > 2" type="button" class="mt-link" @click="hideAll">{{ t('hide_all') }}</button></div>
      <p v-if="smDown" class="mt-warn">{{ t('sm_down') }} <button type="button" class="mt-link" @click="root.spoolmanPing()">{{ t('retry') }}</button></p>
      <ul>
        <li v-for="r in all ? rows : rows.slice(0, 3)" :key="r.key">
          <span class="mt-sw" :class="{none: !colorList(r.d).length}" :style="swatch(colorList(r.d))"></span>
          <div class="mt-notice-t"><strong>{{ slotName(r.ace, r.slot) }}</strong><span>{{ facts(r.d) || t('not_known') }}</span>
            <small>{{ format(r.s) }} · <span class="mt-mono">{{ r.s.uid }}</span></small></div>
          <div class="mt-acts">
            <button type="button" class="ma-btn main" :disabled="smDown" @click="setup({ace: r.ace, slot: r.slot})">{{ t('setup') }}</button>
            <button type="button" class="ma-btn" @click="assign(r.ace, r.slot)">{{ t('assign') }}</button>
            <button type="button" class="ma-btn quiet" @click="later([r.s.uid])">{{ t('later') }}</button>
          </div>
        </li>
      </ul>
      <button v-if="rows.length > 3" type="button" class="mt-link" @click="all = !all">{{ all ? t('show_less') : t('show_all', {n: rows.length}) }}</button>
    </section>`,
  };

  // The same two ways inside the slot window.
  const MaTagPicker = {
    mixins: [base],
    // The slot button that opened the slot window: this window is gone when the next one closes.
    created() { this.opener = document.activeElement; },
    computed: {slot() {
      const p = this.root.picker; if (!p.show || p.ace === null || p.ace === undefined) return null;
      const a = (this.root.state.aces || []).find(x => x.idx === p.ace), s = a && a.slots.find(x => x.idx === p.slot);
      return s && !smDown() && unlinked(a, s) ? s : null;
    }},
    methods: {go(f) { const p = this.root.picker, a = p.ace, s = p.slot; this.root.closePicker(); f === "setup" ? setup({ace: a, slot: s, from_el: this.opener}) : assign(a, s, this.opener); }},
    template: `<div v-if="slot" class="mt-pick">${ICON("tag")}<p>{{ t('pick_msg') }}</p>
      <button type="button" class="ma-btn main" @click="go('setup')">{{ t('setup') }}</button><button type="button" class="ma-btn" @click="go('assign')">{{ t('assign') }}</button></div>`,
  };

  // Tag codes of one spool.
  const MaTagChips = {
    props: {sp: Object}, mixins: [base], data: () => ({busy: "", error: ""}),
    computed: {list() { return codes(this.sp); }},
    methods: {
      add() { addTag(this.sp); },
      // The number both tags of a Bambu Lab roll share says nothing to a reader.
      name(c) { return /^TRAY-/i.test(c) ? t("tray_code") : c; },
      // How many cards of its Bambu Lab roll are known, 0 for any other code.
      roll(c) { return Math.max(0, ...Object.entries(this.sp.rolls || {}).map(([k, l]) => [k, Array.isArray(l) ? l : []]).filter(([k, l]) => [k, ...l].some(x => uidKey(x) === uidKey(c))).map(([, l]) => l.length || 1)); },
      async remove(c) {
        const n = this.roll(c);
        if (!await this.root.askYesNo(t("remove_title"), this.root.tHtml("ui.tags." + (n > 1 ? "remove_roll" : n ? "remove_half" : "remove_msg"), {code: this.name(c), spool: this.root.spoolTitle(this.sp)}), t("ui.common.remove"))) return;
        this.busy = c; const r = await macro("ACE_SPOOL_TAG", {ID: this.sp.id, REMOVE: c});
        this.error = r.ok ? "" : r.error; await this.root.reloadState(); this.busy = ""; leftNote(r);
      },
    },
    template: `<div class="mt-chips"><span v-for="c in list" :key="c" class="mt-chip"><span class="mt-mono" :class="{word: name(c) !== c}" :title="c">{{ name(c) }}</span>
      <button type="button" :disabled="busy === c" :aria-label="t('remove_code', {code: name(c)})" :title="t('remove_code', {code: name(c)})" @click="remove(c)">${ICON("close")}</button></span>
      <button type="button" class="mt-add" :aria-label="t('add_title', {spool: root.spoolTitle(sp)})" @click="add">{{ t('add') }}</button><p v-if="error" class="mt-err" role="alert">{{ error }}</p></div>`,
  };

  // Colour field: swatch with the system picker behind it, hex value, standard colours.
  const MaColor = {
    props: {modelValue: String, colors: Array, invalid: Boolean}, emits: ["update:modelValue"], mixins: [base],
    methods: {type(v) { v = String(v).trim(); this.$emit("update:modelValue", v && !v.startsWith("#") ? "#" + v : v); }, set(v) { this.$emit("update:modelValue", v); }},
    computed: {ok() { return hex6(this.modelValue); }, view() { return this.colors && this.colors.length > 1 ? swatch(this.colors) : this.ok ? {background: this.ok} : {}; }},
    template: `<div class="mt-color"><label class="mt-sw big" :class="{none: !ok}" :style="view"><input type="color" :value="ok || '#000000'" :aria-label="t('f_color')" @input="set($event.target.value)"></label>
      <input type="text" class="mt-hex" :class="{invalid}" :value="modelValue" maxlength="7" spellcheck="false" autocomplete="off" :placeholder="t('choose')" :aria-label="t('f_color')" :aria-invalid="invalid ? 'true' : null" @change="type($event.target.value)">
      <button v-if="modelValue" type="button" class="nt-dlg-x" :aria-label="t('clear')" :title="t('clear')" @click="set('')">${ICON("close")}</button>
      <div class="mt-std"><button v-for="c in root.FILAMENT_SWATCHES" :key="c" type="button" class="nt-sw" :class="{sel: ok === c}" :style="{background: c}" :aria-label="c" :aria-pressed="ok === c ? 'true' : 'false'" :title="c" @click="set(c)"></button></div></div>`,
  };

  // A long list of buttons is one stop of the Tab key; the arrow keys, Home and End go through it.
  const MaRows = {
    template: `<div class="mt-rows" role="group" @keydown="key" @focusin="stop($event.target)"><slot></slot></div>`,
    mounted() { this.stop(); }, updated() { this.stop(); },
    methods: {
      rows() { return [...this.$el.querySelectorAll(".mt-row")].filter(x => !x.disabled); },
      stop(x) { const l = this.rows(); if (!l.includes(x)) x = l.includes(document.activeElement) ? document.activeElement : l.find(b => b.getAttribute("aria-pressed") === "true") || l[0]; l.forEach(b => { b.tabIndex = b === x ? 0 : -1; }); },
      key(e) {
        const l = this.rows(), i = l.indexOf(document.activeElement), n = {ArrowDown: i + 1, ArrowUp: i - 1, Home: 0, End: l.length - 1}[e.key];
        if (i < 0 || n === undefined || e.altKey || e.ctrlKey || e.metaKey) return;
        e.preventDefault(); l[Math.min(Math.max(n, 0), l.length - 1)].focus();
      },
    },
  };

  // Set up, add or edit a spool: library on one side, the form on the other.
  const WinSetup = {
    props: {w: Object}, mixins: [base], components: {MaWin, MaColor, MaRows},
    created() { this.seq = 0; this.search(true); },
    unmounted() { clearTimeout(this.timer); },
    computed: {
      sm() { return this.root.spoolmanConnected && !this.w.id && this.w.head === undefined; }, smDown, changed() { return !this.w.busy && swapped(this.w); },
      sub() { const w = this.w; return w.id ? this.root.spoolTitle((this.root.state.spools || {})[w.id] || {id: w.id}) : w.ace !== undefined ? slotName(w.ace, w.slot) : w.head !== undefined ? t("head_name", {head: this.root.dispIdx(w.head)}) : ""; },
      tagRow() { const g = this.w.tag; return g ? [facts(g.d), range(g.d.min_temp, g.d.max_temp, " °C"), g.d.weight_g ? Math.round(g.d.weight_g) + " g" : ""].filter(Boolean).join(" · ") || t("not_known") : ""; },
      lists() {
        const uniq = (l) => { const m = new Map(); l.forEach(v => { v = String(v || "").trim(); if (v && !m.has(v.toLowerCase())) m.set(v.toLowerCase(), v); }); return [...m.values()]; };
        const db = this.root.pickerDb || {}, mine = Object.values(this.root.state.spools || {}), mat = this.w.f.material, per = db[mat] ? [db[mat]] : Object.values(db), rows = this.w.lib.rows;
        return {
          material: uniq([...(this.root.pickerMaterials || []), ...mine.map(s => s.material), ...rows.map(r => r.material)]),
          brand: uniq([...mine.map(s => s.vendor), ...rows.map(r => r.brand), ...per.flatMap(v => Object.keys(v))]),
          subtype: uniq([...per.flatMap(v => this.w.f.brand && v[this.w.f.brand] ? v[this.w.f.brand] : Object.values(v).flat()), ...mine.map(s => s.subtype)]),
        };
      },
    },
    methods: {
      // Characters a printer command cannot carry. Spoolman takes them.
      wrong(k) { return this.sm ? "" : [...new Set(String(this.w.f[k]).match(/[#*;"]/g) || [])].join(" "); },
      facts, typed(k) { this.w.touched = true; this.w.from[k] = "user"; delete this.w.errors[k]; if (k === "color") this.w.colors = [];
        if (k === "material") { this.w.extra.density = ""; this.w.askDensity = false; delete this.w.errors.density; } },   // it was the value of the other material
      origin(...keys) { const l = keys.map(k => this.w.from[k]); return l.includes("tag") ? t("from_tag") : l.includes("lib") ? t("from_lib") : ""; },
      onType() { clearTimeout(this.timer); this.timer = setTimeout(() => this.search(), 250); },
      async search(first) {
        const l = this.w.lib, n = ++this.seq, q = l.q.trim(); l.busy = true;
        let r = await call("GET", "/filament-library?limit=30&q=" + encodeURIComponent(q));
        if (n !== this.seq) return;
        // The words from the tag may be too narrow for the library: then only the material counts.
        if (first && r.ok && q && !(r.data.rows || []).length && this.w.f.material && q !== this.w.f.material) { l.q = this.w.f.material; return this.search(); }
        l.busy = false; l.error = r.ok ? "" : t("lib_error"); l.rows = r.ok ? r.data.rows || [] : []; l.total = r.ok ? r.data.total : null;
        if (r.ok && !q) T.libTotal = r.data.total;
      },
      // The tag and typed values win; the library fills the rest.
      take(row) {
        const w = this.w, v = {label: row.name, brand: row.brand, material: row.material, subtype: row.subtype, color: colorList(row)[0], weight: num(row.weight_g),
          min_temp: num(row.min_temp) || "", max_temp: num(row.max_temp) || "", bed_min_temp: num(row.bed_min_temp) || "", bed_max_temp: num(row.bed_max_temp) || ""};
        const key = (m) => String(m || "").trim().toLowerCase(), had = key(w.f.material);
        for (const k of FIELDS) if (w.f[k] === "" || w.from[k] === "lib") { w.f[k] = v[k] === undefined || v[k] === null ? "" : v[k]; w.from[k] = w.f[k] === "" ? "" : "lib"; if (k === "color") w.colors = colorList(row).length > 1 ? colorList(row) : []; }
        w.extra.diameter_mm = w.extra.diameter_mm || num(row.diameter_mm); if (had && key(w.f.material) !== had) w.extra.density = ""; if (key(w.f.material) === key(row.material)) w.extra.density = num(row.density) || w.extra.density; w.extra.full = num(row.weight_g) || w.extra.full;
        w.lib.pick = row.id; w.errors = {}; w.error = "";
      },
      check() {
        const f = this.w.f, e = {};
        if (!String(f.material).trim()) e.material = t("err_material");
        if (f.color && !/^#[0-9a-f]{6}$/i.test(f.color)) e.color = t("err_color");
        if (f.weight !== "" && !(Number(f.weight) >= 0 && Number(f.weight) <= 10000)) e.weight = t("err_num", {a: 0, b: 10000});
        for (const [a, b, max] of [["min_temp", "max_temp", 500], ["bed_min_temp", "bed_max_temp", 200]]) {
          if ([f[a], f[b]].some(v => v !== "" && !(Number(v) > 0 && Number(v) <= max))) e[a] = t("err_num", {a: 1, b: max});
          else if (f[a] !== "" && f[b] !== "" && Number(f[a]) > Number(f[b])) e[a] = t("err_range");
        }
        const d = this.w.extra.density;
        if (this.w.askDensity && !(d !== "" && Number(d) >= 0.3 && Number(d) <= 12)) e.density = t("err_num", {a: 0.3, b: 12});
        // Spoolman takes "nothing left" only next to the weight of a full roll.
        const full = this.w.extra.full, empty = this.sm && f.weight !== "" && Number(f.weight) === 0;
        if (empty && !Number(full)) { this.w.askFull = true; e.full = t("p_full_weight"); }
        else if (empty && !(Number(full) >= 1 && Number(full) <= 10000)) { this.w.askFull = true; e.full = t("err_num", {a: 1, b: 10000}); }
        this.w.errors = e;
        return this.showErrors();
      },
      showErrors() {
        const e = this.w.errors;
        if (Object.keys(e).length) this.$nextTick(() => { const x = this.$el.querySelector(".invalid"); if (x) x.focus(); });
        return !Object.keys(e).length;
      },
      async save() {
        const w = this.w; if (w.busy || this.changed || !this.check()) return;
        w.busy = true; w.error = "";
        let r = this.sm ? await this.saveSpoolman() : await this.saveLocal();
        if (this.sm && r && taken(r)) r = await askMove(r.error, t("new_spool", {name: [w.f.brand, w.f.material, w.f.label].filter(Boolean).join(" ")})) ? await this.saveSpoolman(true) : null;
        w.busy = false;
        if (r === null) return;
        if (!r.ok && r.code === "full_weight") { w.askFull = true; w.errors = {full: r.error}; this.showErrors(); return; }
        if (!r.ok && r.code === "density") { w.askDensity = true; w.errors = {density: t("density_need")}; this.showErrors(); return; }
        if (!r.ok) { w.error = r.error; return; }
        if (T.win === w) T.win = null;
        toast(t("saved"));
      },
      async saveLocal() {
        const w = this.w, f = w.f, args = {MATERIAL: String(f.material).trim(), VENDOR: String(f.brand).trim(), SUBTYPE: String(f.subtype).trim(), LABEL: String(f.label).trim(), COLOR: f.color.replace("#", "")};
        for (const [k, a] of [["min_temp", "MINTEMP"], ["max_temp", "MAXTEMP"], ["bed_min_temp", "BEDMIN"], ["bed_max_temp", "BEDMAX"]]) if (f[k] !== "" || w.id) args[a] = Number(f[k]);   // 0 removes a value
        if (w.extra.diameter_mm) args.DIAMETER = w.extra.diameter_mm;
        if (w.extra.density) args.DENSITY = w.extra.density;
        if (f.weight !== "" && f.weight !== w.was) args.WEIGHT = Number(f.weight);
        let r;
        if (w.id) r = await macro("ACE_SPOOL_SET", Object.assign({ID: w.id}, args));
        else {
          // The card number belongs to this one spool. An article code is added only while no other spool has it.
          let sku = [w.code, w.uid].filter(c => c && !this.root.skuHolder(c)).join(",");
          if (!w.uid && w.code && !sku) { sku = await this.root.askFreeSku(w.code); if (sku === null) return null; }
          if (sku) args.SKU = sku;
          if (w.head !== undefined) args.HEAD = w.head; else if (w.ace !== undefined) { args.ACE = w.ace; args.SLOT = w.slot; }
          if (placed(w)) args.UID = w.uid || "NONE";
          for (const k of Object.keys(args)) if (args[k] === "") delete args[k];
          r = await macro("ACE_SPOOL_ADD", args);
          if (r.ok && w.ace !== undefined) await dropLabel(w.ace, w.slot);
        }
        await this.root.reloadState();
        return r;
      },
      async saveSpoolman(move) {
        const w = this.w, f = w.f, n = (v) => v === "" ? null : Number(v);
        const r = await call("POST", "/spoolman/create", {brand: f.brand.trim(), material: f.material.trim(), subtype: f.subtype.trim(), name: f.label.trim(), color: f.color.replace("#", ""), colors: w.colors.map(c => c.slice(1)),
          weight_g: Math.max(n(w.extra.full), n(f.weight)) || null, remaining_g: n(f.weight), density: n(w.extra.density), diameter_mm: n(w.extra.diameter_mm), min_temp: n(f.min_temp), max_temp: n(f.max_temp), bed_min_temp: n(f.bed_min_temp), bed_max_temp: n(f.bed_max_temp),
          library_id: w.lib.pick || null, uid: w.uid, ace: w.ace, slot: w.slot, move: !!move});
        if (r.ok) await dropLabel(w.ace, w.slot);
        await this.root.reloadState();
        const notes = (r.ok && r.data.warnings) || [];
        if (notes.length) this.root.tell("Spoolman", this.root.tHtml("ui.tags.sm_note", {msg: notes.join(" ")}));
        return r;
      },
      async down() { this.w.note = await download(this.w.ace, this.w.slot, this.w.withUid); },
      async guard() { return !this.w.touched || await this.root.askYesNo(t("fmt_discard_title"), t("discard_msg"), t("fmt_discard")); },
      async close() { if (await this.guard()) this.done(); }, done() { T.win = null; }, retry() { this.root.spoolmanPing(); },
    },
    template: `<ma-win wide :title="w.title" :sub="sub" :guard="guard" @close="done">
      <p v-if="sm && smDown" class="mt-warn mt-pad" role="status">{{ t('sm_down') }} <button type="button" class="mt-link" @click="retry">{{ t('retry') }}</button></p>
      <div v-if="w.tag" class="mt-read"><span class="mt-sw" :class="{none: !colorList(w.tag.d).length}" :style="swatch(colorList(w.tag.d))"></span>
        <div><strong>{{ w.tag.fmt }}</strong><span>{{ tagRow }}</span><small class="mt-mono">{{ w.uid }}</small></div>
        <div class="mt-down"><button type="button" class="ma-btn" @click="down">{{ t('download') }}</button>
          <label class="mt-check"><input type="checkbox" v-model="w.withUid"> {{ t('download_uid') }}</label></div>
        <p v-if="w.note" class="mt-err" role="alert">{{ w.note }}</p></div>
      <p v-else-if="!w.id && (w.ace !== undefined || w.head !== undefined)" class="mt-hint mt-pad">{{ w.uid || w.code ? w.uid || w.code : t('no_tag') }}</p>
      <div class="mt-two" :class="{edit: w.id}">
        <section class="mt-lib" :aria-label="t('lib_title')"><h3>{{ t('lib_title') }}</h3>
          <input type="search" v-model="w.lib.q" :placeholder="t('lib_ph')" :aria-label="t('lib_ph')" autocomplete="off" @input="onType">
          <ma-rows :class="{busy: w.lib.busy}" :aria-label="t('lib_title')">
            <button v-for="r in w.lib.rows" :key="r.id" type="button" class="mt-row" :aria-pressed="w.lib.pick === r.id ? 'true' : 'false'" @click="take(r)">
              <span class="mt-sw" :class="{none: !colorList(r).length}" :style="swatch(colorList(r))"></span>
              <span class="mt-row-t"><b>{{ r.name || r.material }}</b><small>{{ facts(r) }}</small></span>
              <small class="mt-row-n">{{ range(r.min_temp, r.max_temp, ' °C') }}</small></button>
            <p v-if="w.lib.error" class="mt-err mt-pad">{{ w.lib.error }}</p><p v-else-if="!w.lib.busy && !w.lib.rows.length" class="mt-hint mt-pad">{{ t('lib_none') }}</p>
          </ma-rows>
          <p class="mt-hint">{{ w.lib.total > w.lib.rows.length ? t('lib_more', {n: w.lib.rows.length, total: w.lib.total}) : t('lib_hint') }}</p>
        </section>
        <form class="mt-form" @submit.prevent="save" novalidate>
          <div class="mt-f full"><label for="mt-label">{{ t('f_label') }} <i>{{ origin('label') }}</i></label><input id="mt-label" v-model="w.f.label" maxlength="60" autocomplete="off" @input="typed('label')"><p v-if="wrong('label')" class="mt-hint">{{ t('left_out', {chars: wrong('label')}) }}</p></div>
          <div class="mt-f"><label for="mt-brand">{{ t('f_brand') }} <i>{{ origin('brand') }}</i></label><input id="mt-brand" v-model="w.f.brand" list="mt-brands" maxlength="40" autocomplete="off" :placeholder="t('choose')" @input="typed('brand')"><p v-if="wrong('brand')" class="mt-hint">{{ t('left_out', {chars: wrong('brand')}) }}</p></div>
          <div class="mt-f"><label for="mt-material">{{ t('f_material') }} <i>{{ origin('material') }}</i></label><input id="mt-material" v-model="w.f.material" list="mt-materials" maxlength="24" autocomplete="off" :placeholder="t('choose')" :class="{invalid: w.errors.material}" :aria-invalid="w.errors.material ? 'true' : null" aria-describedby="mt-material-e" @input="typed('material')">
            <p v-if="w.errors.material" id="mt-material-e" class="mt-err">{{ w.errors.material }}</p><p v-else-if="wrong('material')" class="mt-hint">{{ t('left_out', {chars: wrong('material')}) }}</p></div>
          <div class="mt-f"><label for="mt-subtype">{{ t('f_subtype') }} <i>{{ origin('subtype') }}</i></label><input id="mt-subtype" v-model="w.f.subtype" list="mt-subtypes" maxlength="32" autocomplete="off" :placeholder="t('choose')" @input="typed('subtype')"><p v-if="wrong('subtype')" class="mt-hint">{{ t('left_out', {chars: wrong('subtype')}) }}</p></div>
          <div class="mt-f"><label for="mt-weight">{{ t('f_weight') }} <i>{{ origin('weight') }}</i></label><input id="mt-weight" v-model="w.f.weight" type="number" inputmode="numeric" min="0" max="10000" list="spool-weights" :class="{invalid: w.errors.weight}" aria-describedby="mt-weight-h" @input="typed('weight')">
            <p id="mt-weight-h" :class="w.errors.weight ? 'mt-err' : 'mt-hint'">{{ w.errors.weight || t('weight_hint') }}</p></div>
          <div v-if="w.askFull" class="mt-f full"><label for="mt-full">{{ t('f_full') }}</label><input id="mt-full" v-model="w.extra.full" type="number" inputmode="numeric" min="1" max="10000" list="spool-weights" :class="{invalid: w.errors.full}" :aria-invalid="w.errors.full ? 'true' : null" aria-describedby="mt-full-h" @input="w.touched = true; delete w.errors.full">
            <p id="mt-full-h" :class="w.errors.full ? 'mt-err' : 'mt-hint'">{{ w.errors.full || t('full_need') }}</p></div>
          <div class="mt-f full"><span class="mt-lab">{{ t('f_color') }} <i>{{ origin('color') }}</i></span><ma-color v-model="w.f.color" :colors="w.colors" :invalid="!!w.errors.color" @update:model-value="typed('color')"></ma-color>
            <p v-if="w.errors.color" class="mt-err">{{ w.errors.color }}</p><p v-else-if="w.colors.length > 1" class="mt-hint">{{ t('multi_hint') }}</p></div>
          <div class="mt-f"><span class="mt-lab">{{ t('f_nozzle') }} <i>{{ origin('min_temp', 'max_temp') }}</i></span><div class="mt-pair">
            <input v-model="w.f.min_temp" type="number" inputmode="numeric" :placeholder="t('min')" :aria-label="t('f_nozzle') + ' ' + t('min')" :class="{invalid: w.errors.min_temp}" @input="typed('min_temp')"><span>–</span>
            <input v-model="w.f.max_temp" type="number" inputmode="numeric" :placeholder="t('max')" :aria-label="t('f_nozzle') + ' ' + t('max')" @input="typed('max_temp'); typed('min_temp')"></div><p v-if="w.errors.min_temp" class="mt-err">{{ w.errors.min_temp }}</p></div>
          <div class="mt-f"><span class="mt-lab">{{ t('f_bed') }} <i>{{ origin('bed_min_temp', 'bed_max_temp') }}</i></span><div class="mt-pair">
            <input v-model="w.f.bed_min_temp" type="number" inputmode="numeric" :placeholder="t('min')" :aria-label="t('f_bed') + ' ' + t('min')" :class="{invalid: w.errors.bed_min_temp}" @input="typed('bed_min_temp')"><span>–</span>
            <input v-model="w.f.bed_max_temp" type="number" inputmode="numeric" :placeholder="t('max')" :aria-label="t('f_bed') + ' ' + t('max')" @input="typed('bed_max_temp'); typed('bed_min_temp')"></div><p v-if="w.errors.bed_min_temp" class="mt-err">{{ w.errors.bed_min_temp }}</p></div>
          <div v-if="w.askDensity" class="mt-f full"><label for="mt-density">{{ t('f_density') }} <i>g/cm³</i></label><input id="mt-density" v-model="w.extra.density" type="number" inputmode="decimal" step="any" min="0.3" max="12" :class="{invalid: w.errors.density}" :aria-invalid="w.errors.density ? 'true' : null" aria-describedby="mt-density-h" @input="w.touched = true; delete w.errors.density">
            <p id="mt-density-h" :class="w.errors.density ? 'mt-err' : 'mt-hint'">{{ w.errors.density || t('density_need') }}</p></div>
          <p class="mt-hint full">{{ t('temp_hint') }}</p><button type="submit" hidden></button>
        </form>
        <datalist id="mt-materials"><option v-for="v in lists.material" :key="v" :value="v"></option></datalist>
        <datalist id="mt-brands"><option v-for="v in lists.brand" :key="v" :value="v"></option></datalist>
        <datalist id="mt-subtypes"><option v-for="v in lists.subtype" :key="v" :value="v"></option></datalist>
      </div>
      <template #foot><p v-if="w.error || changed" class="mt-err" role="alert">{{ changed ? t('p_slot_changed') : w.error }}</p><p v-else-if="sm" class="mt-hint">{{ t('sm_hint') }}</p>
        <button type="button" class="ma-btn" @click="close">{{ t('ui.common.cancel') }}</button>
        <button type="button" class="ma-btn main" :disabled="w.busy || changed" @click="save">{{ w.busy ? t('ui.common.saving') : t(sm ? 'save_sm' : 'save_local') }}</button></template>
    </ma-win>`,
  };

  // Link the tag in a slot to a spool that exists.
  const WinAssign = {
    props: {w: Object}, mixins: [base], components: {MaWin, MaRows},
    created() { if (this.root.spoolmanConnected) this.searchSm(); }, unmounted() { clearTimeout(this.timer); },
    computed: {
      smDown, changed() { return !this.w.busy && swapped(this.w); },
      rows() {
        const words = this.w.q.trim().toLowerCase().split(/\s+/).filter(Boolean), here = this.w.ace + "_" + this.w.slot, r = this.root;
        return Object.values(r.state.spools || {}).filter(r.spoolWorldOk).filter(sp => { const h = [r.spoolTitle(sp), sp.sku, sp.color].join(" ").toLowerCase(); return words.every(x => h.includes(x)); })
          .map(sp => ({id: sp.id, key: "l" + sp.id, sp, title: r.spoolTitle(sp), colors: spoolColors(sp), at: r.spoolSlotLabel(sp), locked: r.spoolMoveLocked(sp, here)}))
          .sort((a, b) => a.locked - b.locked || a.title.localeCompare(b.title));
      },
      sm() { const have = new Set(Object.values(this.root.state.spools || {}).map(s => String(s.spoolman_id || ""))); return this.w.sm.filter(r => !have.has(String(r.spoolman_id))); },
    },
    methods: {
      onType() { if (!this.root.spoolmanConnected) return; clearTimeout(this.timer); this.timer = setTimeout(() => this.searchSm(), 300); },
      async searchSm() { const r = await call("GET", "/spoolman/search?q=" + encodeURIComponent(this.w.q.trim())); this.w.sm = r.ok ? r.data.rows || [] : []; this.w.smError = r.ok ? "" : r.error; },
      async save() {
        const w = this.w, p = w.pick; if (!p || w.busy || this.changed) return;
        w.busy = true; w.error = "";
        try { w.error = await this.link(w, p); } finally { w.busy = false; }
      },
      // "" when it is done or the user said no, else what went wrong.
      async link(w, p) {
        const r0 = this.root, sm = r0.spoolmanConnected, to = p.sm ? p.title : r0.spoolTitle(p.sp), known = !p.sm || Object.values(r0.state.spools || {}).some(s => String(s.spoolman_id || "") === String(p.sm));
        let id = p.id, move = false, note = "";
        if (sm) {   // asked before anything changes, also when an archived spool has the tag
          const h = await call("GET", "/spoolman/tag?uid=" + encodeURIComponent(w.uid)); if (!h.ok) return h.error;
          if (h.data.spool_id && h.data.spool_id !== String(p.sm || p.sp.spoolman_id || "")) { if (!await askMove(t(h.data.archived ? "p_taken_archived" : "p_taken", {id: h.data.spool_id}), to)) return ""; move = true; }
        }
        if (p.sm) { const a = await call("POST", "/spoolman/adopt", {spoolman_id: p.sm}); if (!a.ok) return a.error; id = a.data.id; }
        const r = await macro("ACE_SPOOL_ASSIGN", {ACE: w.ace, SLOT: w.slot, ID: id, UID: w.uid || "NONE", LEARN_UID: 1});
        if (!r.ok) { if (!known) await macro("ACE_SPOOL_DELETE", {ID: id}); await r0.reloadState(); return r.error; }
        if (sm && w.uid) {
          const add = (m) => macro("ACE_SPOOL_TAG", Object.assign({ID: id, ADD: w.uid}, m ? {MOVE: 1} : {}));
          let l = await add(move); if (taken(l) && await askMove(l.error, to)) l = await add(true);
          note = !l.ok ? l.error : l.data.spoolman && l.data.spoolman.ok === false ? l.data.spoolman.error || "?" : ""; if (!note) leftNote(l);
        }
        await dropLabel(w.ace, w.slot); await r0.reloadState(); T.win = null;
        if (note) r0.tell("Spoolman", r0.tHtml("ui.tags.not_linked", {msg: note})); else toast(t("saved"));
        return "";
      },
      close() { T.win = null; },
    },
    template: `<ma-win :title="t('assign_title')" :sub="slotName(w.ace, w.slot) + ' · ' + w.uid" @close="close"><p v-if="smDown" class="mt-warn mt-pad" role="status">{{ t('sm_down') }} <button type="button" class="mt-link" @click="root.spoolmanPing()">{{ t('retry') }}</button></p><div class="mt-lib solo">
      <input type="search" v-model="w.q" :placeholder="t('assign_ph')" :aria-label="t('assign_ph')" autocomplete="off" @input="onType">
      <ma-rows :aria-label="t('assign_title')"><button v-for="r in rows" :key="r.key" type="button" class="mt-row" :disabled="r.locked" :aria-pressed="w.pick && w.pick.key === r.key ? 'true' : 'false'" @click="w.pick = r">
          <span class="mt-sw" :class="{none: !r.colors.length}" :style="swatch(r.colors)"></span><span class="mt-row-t"><b>{{ r.title }}</b><small>{{ [root.spoolWeightLabel(r.sp), r.at].filter(Boolean).join(' · ') }}</small></span></button>
        <template v-if="sm.length"><h3>{{ t('assign_sm') }}</h3><button v-for="r in sm" :key="'s' + r.spoolman_id" type="button" class="mt-row" :aria-pressed="w.pick && w.pick.sm === r.spoolman_id ? 'true' : 'false'" @click="w.pick = {sm: r.spoolman_id, title: r.name || '#' + r.spoolman_id}">
          <span class="mt-sw" :class="{none: !colorList(r).length}" :style="swatch(colorList(r))"></span><span class="mt-row-t"><b>{{ r.name || '#' + r.spoolman_id }}</b><small>{{ [r.vendor, r.material, r.weight_g != null ? Math.round(r.weight_g) + ' g' : ''].filter(Boolean).join(' · ') }}</small></span><small class="mt-row-n">SM{{ r.spoolman_id }}</small></button></template>
        <p v-if="w.smError" class="mt-err mt-pad">Spoolman: {{ w.smError }}</p><p v-else-if="!rows.length && !sm.length" class="mt-hint mt-pad">{{ t('assign_none') }}</p></ma-rows></div>
      <template #foot><p v-if="w.error || changed" class="mt-err" role="alert">{{ changed ? t('p_slot_changed') : w.error }}</p><button type="button" class="ma-btn" @click="close">{{ t('ui.common.cancel') }}</button>
        <button type="button" class="ma-btn main" :disabled="!w.pick || w.busy || changed" @click="save">{{ w.busy ? t('ui.common.saving') : t('assign_go') }}</button></template></ma-win>`,
  };

  // Add a tag to a spool: the last read of a slot, or a typed code.
  const WinAdd = {
    props: {w: Object}, mixins: [base], components: {MaWin, MaRows},
    computed: {
      sp() { return (this.root.state.spools || {})[this.w.id] || {id: this.w.id}; },
      reads() {
        const out = [];
        for (const a of this.root.state.aces || []) for (const s of a.slots || []) if (s.uid && s.state !== "empty") { const h = holder(s.uid); if (h !== this.sp) out.push({key: a.idx + "_" + s.idx, uid: s.uid, name: slotName(a.idx, s.idx), fmt: format(s), colors: colorList(tagData(s)), h}); }
        return out.sort((x, y) => !!x.h - !!y.h);
      },
    },
    methods: {
      async save() {
        const w = this.w, code = cleanCode(w.code || w.pick); if (!code || w.busy) return;
        if (/[\s,;*"'#=]/.test(code)) { w.error = t("bad_code"); return; }
        const id = this.root.skuHolder(code), r0 = this.root, args = {ID: w.id, ADD: code}, other = id !== null && String(id) !== String(w.id) ? r0.state.spools[id] : null;
        if (String(id) === String(w.id)) { T.win = null; return; }
        if (other) { if (!await r0.askYesNo(t("move_title"), r0.tHtml("ui.tags.move_msg", {code, spool: r0.spoolTitle(other), to: r0.spoolTitle(this.sp)}), t("move"))) return; args.MOVE = 1; }
        w.busy = true; w.error = ""; let r = await macro("ACE_SPOOL_TAG", args);
        // Spoolman has this tag on a spool the printer does not know.
        if (taken(r) && !args.MOVE) {
          if (!await askMove(r.error, r0.spoolTitle(this.sp))) { w.busy = false; return; }
          r = await macro("ACE_SPOOL_TAG", Object.assign(args, {MOVE: 1}));
        }
        await r0.reloadState(); w.busy = false;
        if (!r.ok) { w.error = r.error; return; }
        T.win = null; if (r.data.spoolman && r.data.spoolman.ok === false) r0.tell("Spoolman", r0.tHtml("ui.tags.sm_note", {msg: r.data.spoolman.error || ""})); else leftNote(r);
      },
      close() { T.win = null; }, spoolTitle(sp) { return this.root.spoolTitle(sp); },
    },
    template: `<ma-win :title="t('add')" :sub="spoolTitle(sp)" @close="close"><div class="mt-lib solo"><h3>{{ t('add_from') }}</h3>
      <ma-rows :aria-label="t('add_from')"><button v-for="r in reads" :key="r.key" type="button" class="mt-row" :aria-pressed="!w.code && w.pick === r.uid ? 'true' : 'false'" @click="w.pick = r.uid; w.code = ''">
        <span class="mt-sw" :class="{none: !r.colors.length}" :style="swatch(r.colors)"></span><span class="mt-row-t"><b>{{ r.name }}</b><small>{{ r.fmt }} · <span class="mt-mono">{{ r.uid }}</span></small><small v-if="r.h">{{ t('belongs', {spool: spoolTitle(r.h)}) }}</small></span></button>
        <p v-if="!reads.length" class="mt-hint mt-pad">{{ t('add_none') }}</p></ma-rows>
      <div class="mt-f"><label for="mt-code">{{ t('add_type') }}</label><input id="mt-code" v-model="w.code" maxlength="64" spellcheck="false" autocomplete="off" aria-describedby="mt-code-h" @keyup.enter="save"><p id="mt-code-h" class="mt-hint">{{ t('add_hint') }}</p></div></div>
      <template #foot><p v-if="w.error" class="mt-err" role="alert">{{ w.error }}</p><button type="button" class="ma-btn" @click="close">{{ t('ui.common.cancel') }}</button>
        <button type="button" class="ma-btn main" :disabled="!(w.code.trim() || w.pick) || w.busy" @click="save">{{ w.busy ? t('ui.common.saving') : t('add') }}</button></template></ma-win>`,
  };

  // One tag format: read, write, test, save.
  const WinFormat = {
    props: {w: Object}, mixins: [base], components: {MaWin},
    data: () => ({GUIDE}),
    computed: {
      ro() { return this.w.source === "builtin"; }, dirty() { return !this.ro && this.w.text !== this.w.was; }, slots: () => T.captures, templates: () => T.formats || [],
      title() { return this.w.source === "new" ? t("fmt_new_title") : this.w.name || this.w.id; },
      lines() { // 8 bytes a line: offset, hex, text
        const h = (this.w.test.dump || "").replace(/[^0-9a-f]/gi, "").toUpperCase(), out = [];
        for (let i = 0; i < h.length; i += 16) { const b = h.slice(i, i + 16).match(/../g) || []; out.push(String(i / 2).padStart(3, " ") + "  " + b.join(" ").padEnd(24, " ") + b.map(x => { const c = parseInt(x, 16); return c > 31 && c < 127 ? String.fromCharCode(c) : "."; }).join("")); }
        return out.join("\n");
      },
      result() {
        const r = this.w.test.result; if (!r || !r.matched) return [];
        const f = Object.assign({}, r.fields || {}), out = [], put = (label, v, colors) => { if (v !== undefined && v !== null && v !== "") out.push({label, v, colors}); };
        const c = colorList(f);
        put(t("f_material"), f.material); put(t("f_subtype"), f.subtype); put(t("f_brand"), f.brand); if (c.length) put(t("f_color"), [f.color_name, c.map(x => x.toUpperCase()).join(" ")].filter(Boolean).join(" · "), c); else put(t("f_color"), f.color_name);
        put(t("f_nozzle"), range(f.min_temp, f.max_temp, "")); put(t("f_bed"), range(f.bed_min_temp, f.bed_max_temp, "")); put(t("f_drying"), [f.dry_temp && f.dry_temp + " °C", f.dry_hours && f.dry_hours + " h"].filter(Boolean).join(" · "));
        put(t("f_weight"), f.weight_g && Math.round(f.weight_g)); put(t("f_diameter"), f.diameter_mm && f.diameter_mm + " mm"); put(t("f_density"), f.density && f.density + " g/cm³"); put(t("f_spool_id"), f.spool_id);
        return out;
      },
      testProblems() { return problemTexts(this.w.test.result); },
    },
    watch: {"w.test.src": {immediate: true, handler: "loadDump"}},
    methods: {
      captureName,
      async loadDump() {
        const x = this.w.test, src = x.src; x.result = null; x.error = ""; x.dump = null; if (src === "hex") return;
        const [a, s] = src.split(":"), r = await call("GET", "/tags/capture?ace=" + a + "&slot=" + s); if (x.src !== src) return;
        if (r.ok) x.dump = r.data.hex || ""; else x.error = r.status === 404 ? t("no_capture") : r.error;
      },
      parse() {
        const w = this.w; w.problems = []; w.error = ""; w.note = "";
        if (new Blob([w.text]).size > MAX_FILE) { w.problems = [t("too_big")]; return null; }
        try { const o = JSON.parse(w.text); if (o && typeof o === "object" && !Array.isArray(o)) return o; w.problems = [t("bad_json")]; }
        catch (e) {
          const p = /position (\d+)/.exec(e.message), l = /line (\d+)/.exec(e.message), n = l ? +l[1] : p ? w.text.slice(0, +p[1]).split("\n").length : 0;
          w.problems = [n ? t("bad_json_line", {line: n}) : t("bad_json")];
        }
        return null;
      },
      async test() {
        const x = this.w.test, body = {}; x.result = null; x.error = "";
        const o = this.parse(); if (!o) return; body.format = o;
        if (x.src === "hex") {
          let h = x.hex.trim(); if (!h) { x.error = t("test_need"); return; }
          if (h.startsWith("{")) { try { h = String(JSON.parse(h).hex || ""); } catch (e) { h = "?"; } }           // a downloaded tag data file
          h = h.replace(/0x|[\s:,-]/gi, ""); if (!h || h.length % 2 || /[^0-9a-f]/i.test(h)) { x.error = t("bad_hex"); return; }
          body.hex = h;
        } else body.capture = x.src;
        x.busy = true; const r = await call("POST", "/tag-formats/test", body); x.busy = false;
        if (r.ok) x.result = r.data; else x.error = r.problems.join(" ") || r.error;
        this.$nextTick(() => { const e = this.$refs.res; if (e) e.scrollIntoView({block: "nearest"}); });
      },
      async pickFile(ev) {
        const f = ev.target.files[0]; ev.target.value = ""; if (!f) return; this.w.problems = [];
        if (f.size > MAX_FILE) { this.w.problems = [t("too_big")]; return; }
        this.w.text = await f.text(); this.w.test.result = null; this.w.note = "";
      },
      async template() {
        const id = this.w.template; if (!id) return;
        if (this.dirty && !await this.root.askYesNo(t("fmt_discard_title"), t("fmt_discard_msg"), t("fmt_discard"))) { this.w.template = ""; return; }
        const r = await call("GET", "/tag-formats/" + encodeURIComponent(id)); if (!r.ok) { this.w.error = r.error; return; } this.copy(r.data);
      },
      freeId(id) { const used = new Set((T.formats || []).map(f => f.id)); let n = 1, x = id.slice(0, 40); while (used.has(x)) x = id.slice(0, 36) + "-" + ++n; return x; },
      // A copy gets an id no other format has, so it does not replace the format it came from or an earlier copy.
      copy(o) {
        const c = JSON.parse(JSON.stringify(o)); c.id = this.freeId("my-" + String(o.id || "format").replace(/^my-/, "")); c.name = String(o.name || o.id || "") + " (" + t("fmt_copy") + ")";
        const keep = this.w.test; openFormat({text: pretty(c) + "\n"}); T.win.test.src = keep.src; T.win.test.hex = keep.hex; T.win.template = this.w.template;
      },
      useTemplate() { const o = this.parse(); if (o) this.copy(o); },
      exportFile() { const o = this.parse(); save(((o && o.id) || this.w.id || "tag-format") + ".json", this.w.text); },
      async save() {
        const w = this.w, o = this.parse(); if (!o || w.busy) return;
        const send = (replace) => call("POST", "/tag-formats", {format: o, replace});
        w.busy = true; let r = await send(w.source === "user" && o.id === w.id);
        if (!r.ok && r.code === "exists") {
          const f = (T.formats || []).find(x => x.source === "user" && x.id === o.id) || {};
          r = await this.root.askYesNo(t("fmt_replace_title"), this.root.tHtml("ui.tags.fmt_replace_msg", {name: f.name || o.id, id: o.id}), t("fmt_replace")) ? await send(true) : null;
        }
        w.busy = false; if (!r) return;
        if (!r.ok) { if (r.problems.length) w.problems = r.problems; else w.error = r.error; return; }
        await loadFormats(); T.win = null; toast(t("fmt_saved", {name: o.name || r.data.id}));
      },
      async del() {
        const w = this.w; if (!await this.root.askYesNo(t("fmt_delete"), this.root.tHtml("ui.tags.fmt_delete_msg", {name: this.title}), t("ui.common.delete"))) return;
        w.busy = true; const r = await call("DELETE", "/tag-formats/" + encodeURIComponent(w.id)); w.busy = false;
        if (!r.ok) { w.error = r.error; return; } await loadFormats(); T.win = null;
      },
      async guard() { return !this.dirty || await this.root.askYesNo(t("fmt_discard_title"), t("fmt_discard_msg"), t("fmt_discard")); },
      async close() { if (await this.guard()) T.win = null; }, done() { T.win = null; },
    },
    template: `<ma-win wide :title="title" :sub="ro ? t('fmt_builtin') : ''" :guard="guard" @close="done"><div class="mt-two fmt">
      <section class="mt-code"><h3><label for="mt-json">{{ t('fmt_json') }}</label></h3>
        <div v-if="w.source === 'new'" class="mt-start"><select v-model="w.template" :aria-label="t('fmt_template')" @change="template"><option value="">{{ t('fmt_template') }}</option><option v-for="f in templates" :key="f.id" :value="f.id">{{ f.name }}</option></select>
          <button type="button" class="ma-btn" @click="$refs.file.click()">{{ t('fmt_file') }}</button><input ref="file" type="file" accept=".json,application/json" hidden @change="pickFile"></div>
        <textarea id="mt-json" v-model="w.text" :readonly="ro" spellcheck="false" autocapitalize="off" autocomplete="off" wrap="off" :class="{invalid: w.problems.length}" :placeholder="t('fmt_ph')" @input="w.problems = []; w.note = ''; w.test.result = null; w.test.error = ''"></textarea>
        <div v-if="w.problems.length" class="mt-problems" role="alert"><strong>{{ t('problems') }}</strong><ul><li v-for="p in w.problems" :key="p">{{ p }}</li></ul></div>
        <p v-if="!ro" class="mt-hint"><a :href="GUIDE" target="_blank" rel="noopener noreferrer">{{ t('fmt_guide') }}</a></p></section>
      <section class="mt-test"><h3>{{ t('test') }}</h3>
        <div class="mt-start"><select v-model="w.test.src" :aria-label="t('test_from')"><option v-for="k in slots" :key="k" :value="k">{{ t('test_slot', {slot: captureName(k)}) }}</option><option value="hex">{{ t('test_hex') }}</option></select>
          <button type="button" class="ma-btn main" :disabled="w.test.busy || !w.text.trim()" @click="test">{{ t('test_run') }}</button></div>
        <template v-if="w.test.src === 'hex'"><textarea class="small" v-model="w.test.hex" spellcheck="false" autocapitalize="off" autocomplete="off" :aria-label="t('test_hex')" :placeholder="t('test_hex_ph')" @input="w.test.result = null; w.test.error = ''"></textarea></template>
        <p v-if="w.test.error" class="mt-err" role="alert">{{ w.test.error }}</p>
        <div v-if="w.test.result" ref="res" class="mt-result" :class="{ok: w.test.result.matched}" role="status"><strong>{{ t(w.test.result.matched ? 'test_ok' : testProblems.length ? 'problems' : 'test_no') }}</strong>
          <ul v-if="testProblems.length"><li v-for="p in testProblems" :key="p">{{ p }}</li></ul>
          <dl v-if="result.length"><div v-for="r in result" :key="r.label"><dt>{{ r.label }}</dt><dd><span v-if="r.colors" class="mt-sw" :style="swatch(r.colors)"></span>{{ r.v }}</dd></div></dl></div>
        <details v-if="lines" class="mt-dump"><summary>{{ t('test_show') }}</summary><p class="mt-hint">{{ t('dump_hint') }}</p><pre tabindex="0">{{ lines }}</pre></details></section></div>
      <template #foot><p v-if="w.error" class="mt-err" role="alert">{{ w.error }}</p>
        <button v-if="w.source === 'user'" type="button" class="ma-btn danger" :disabled="w.busy" @click="del">{{ t('ui.common.delete') }}</button>
        <button v-if="w.source !== 'new'" type="button" class="ma-btn" @click="exportFile">{{ t('fmt_export') }}</button>
        <button v-if="ro" type="button" class="ma-btn main" @click="useTemplate">{{ t('fmt_use') }}</button>
        <template v-else><button type="button" class="ma-btn" @click="close">{{ t('ui.common.cancel') }}</button><button type="button" class="ma-btn main" :disabled="w.busy || !w.text.trim()" @click="save">{{ w.busy ? t('ui.common.saving') : t('fmt_save') }}</button></template></template></ma-win>`,
  };

  // List of the formats on the Spools page.
  const MaTagFormats = {
    mixins: [base], data: () => ({GUIDE, ISSUE: REPO + "/issues/new?template=tag_format.yml", busy: "", error: "", slot: "", note: "", withUid: false}), created() { loadFormats(); },
    computed: {
      list: () => T.formats || [], loadError: () => T.fmtError, slots: () => T.captures,
      seq() { const f = this.root.state.tag_formats; return (f && f.seq) + "/" + this.root.state.tag_capture_seq; }, chosen: {get() { return T.captures.includes(this.slot) ? this.slot : T.first; }, set(v) { this.slot = v; }},
    },
    watch: {seq: () => loadFormats()},
    methods: {
      captureName, problemTexts, load: loadFormats, add() { openFormat({}); },
      http(u) { return /^https?:\/\//i.test(u || "") ? u : ""; },
      source(f) { return f.source === "builtin" ? t("fmt_builtin") : f.replaces ? t("fmt_replaces") : t("fmt_user"); },
      async open(f) { this.error = ""; const r = await call("GET", "/tag-formats/" + encodeURIComponent(f.id)); if (!r.ok) { this.error = r.error; return; } const text = pretty(r.data) + "\n"; openFormat({id: f.id, name: f.name, source: f.source, text, was: text, problems: problemTexts(f)}); },
      async toggle(f) { this.busy = f.id; this.error = ""; const r = await call("PUT", "/tag-formats/" + encodeURIComponent(f.id), {enabled: !f.enabled}); if (!r.ok) this.error = r.error; await loadFormats(); this.busy = ""; },
      async down() { const [a, s] = this.chosen.split(":"); this.note = await download(a, s, this.withUid); },
    },
    template: `<section class="mt-formats" aria-labelledby="mt-formats-t"><div class="mt-formats-h"><div><h3 id="mt-formats-t">{{ t('fmts') }}</h3><p>{{ t('fmts_hint') }} <a :href="GUIDE" target="_blank" rel="noopener noreferrer">{{ t('fmt_guide') }}</a></p></div>
        <button type="button" class="ma-btn" :disabled="!!loadError" @click="add">{{ t('fmt_add') }}</button></div>
      <p v-if="loadError" class="mt-err mt-pad">{{ loadError }} <button type="button" class="mt-link" @click="load">{{ t('retry') }}</button></p><p v-if="error" class="mt-err mt-pad" role="alert">{{ error }}</p>
      <ul v-if="list.length" class="mt-flist"><li v-for="f in list" :key="f.source + f.id" :class="{off: !f.enabled, bad: (f.problems || []).length}">
        <button type="button" role="switch" class="mt-switch" :aria-checked="f.enabled ? 'true' : 'false'" :aria-label="t('fmt_on', {name: f.name || f.id})" :disabled="busy === f.id" @click="toggle(f)"><i></i></button>
        <div class="mt-fl-t"><strong>{{ f.name || f.id }}</strong><span>{{ source(f) }}<template v-if="http(f.spec)"> · <a :href="http(f.spec)" target="_blank" rel="noopener noreferrer">{{ t('fmt_spec') }}</a></template></span>
          <ul v-if="(f.problems || []).length" class="mt-err"><li v-for="p in problemTexts(f)" :key="p">{{ p }}</li></ul></div>
        <button type="button" class="ma-btn" :aria-label="t(f.source === 'user' ? 'edit' : 'fmt_open') + ' ' + (f.name || f.id)" @click="open(f)">{{ t(f.source === 'user' ? 'edit' : 'fmt_open') }}</button></li></ul>
      <div v-if="slots.length" class="mt-share"><div><h4>{{ t('share') }}</h4><p>{{ t('share_msg') }} <a :href="ISSUE" target="_blank" rel="noopener noreferrer">{{ t('share_link') }}</a></p><p v-if="note" class="mt-err" role="alert">{{ note }}</p></div>
        <div class="mt-share-b"><select v-model="chosen" :aria-label="t('test_from')"><option v-for="k in slots" :key="k" :value="k">{{ captureName(k) }}</option></select><button type="button" class="ma-btn" @click="down">{{ t('download') }}</button>
          <label class="mt-check"><input type="checkbox" v-model="withUid"> {{ t('download_uid') }}</label></div></div></section>`,
  };

  // Tags that are on one spool here and on another one in Spoolman. Moving them is up to the user.
  const MaTagConflicts = {
    mixins: [base], data: () => ({rows: [], busy: "", error: ""}),
    created() { this.load(); this.timer = setInterval(this.load, 30000); }, unmounted() { clearInterval(this.timer); },
    computed: {codes() { return Object.values(this.root.state.spools || {}).map(s => s.sku).join("|"); }},
    watch: {codes() { this.load(); }},
    methods: {
      spool(c) { return this.root.spoolTitle((this.root.state.spools || {})[c.id] || {id: c.id}); },
      async load() { const r = await call("GET", "/spoolman/status"); if (r.ok) this.rows = r.data.tag_conflicts || []; },
      async move(c) {
        this.busy = c.uid; const r = await macro("ACE_SPOOL_TAG", {ID: c.id, ADD: c.uid, MOVE: 1}), s = (r.ok && r.data.spoolman) || {};
        this.error = !r.ok ? r.error : s.ok === false ? s.error || "" : ""; await this.root.reloadState(); await this.load(); this.busy = ""; leftNote(r);
      },
    },
    template: `<section v-if="rows.length || error" class="mt-notice mt-conf" aria-labelledby="mt-conf-t">
      <div class="mt-notice-h">${ICON("tag")}<h2 id="mt-conf-t">{{ t('conf_title') }}</h2></div><p v-if="error" class="mt-err" role="alert">{{ error }}</p>
      <ul><li v-for="c in rows" :key="c.uid + c.id"><p>{{ c.holder_spool_id !== null ? t('conf_spool', {code: c.uid, spool: spool(c), id: c.holder_spool_id}) : t('conf_filament', {code: c.uid, spool: spool(c), id: c.holder_filament_id}) }}</p>
        <button v-if="c.holder_spool_id !== null" type="button" class="ma-btn" :disabled="busy === c.uid" @click="move(c)">{{ t('conf_move') }}</button></li></ul></section>`,
  };

  const MaTagWindows = {
    components: {WinSetup, WinAssign, WinAdd, WinFormat}, computed: {w: () => T.win, toast: () => T.toast, is() { return {setup: "WinSetup", assign: "WinAssign", add: "WinAdd", format: "WinFormat"}[T.win.kind]; }},
    template: `<component v-if="w" :is="is" :w="w" :key="w.kind + (w.source || '')"></component><datalist id="spool-weights"><option v-for="g in [1000, 750, 500, 250]" :key="g" :value="g"></option></datalist>
      <div class="mt-toast" role="status"><p v-if="toast">{{ toast }}</p></div>`,
  };

  window.$maTags = {
    setup, edit, format, isNew: (a, s) => unlinked(a, s) && !smDown() && !T.later.includes(uidKey(s.uid)), slotColors, spoolColors: (sp) => root ? spoolColors(sp) : [], split,
    install(app) {
      app.mixin({beforeCreate() { if (!root && !this.$parent) root = this; }});
      app.config.globalProperties.$maTags = window.$maTags;
      app.component("MaTagNotice", MaTagNotice).component("MaTagPicker", MaTagPicker).component("MaTagChips", MaTagChips).component("MaTagFormats", MaTagFormats).component("MaTagConflicts", MaTagConflicts).component("MaTagWindows", MaTagWindows);
    },
  };
})();

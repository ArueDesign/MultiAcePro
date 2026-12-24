// Shell helpers for the redesigned multiACE page. Loaded after Vue and before app.js; app.js gets this object as $ma.
(function () {
  "use strict";
  var KEY = "multiace.stage", panel = /[?&]panel=1\b/.test(location.search);
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) {} return null; }
  var ICONS = {dashboard: 1, control: 1, history: 1, queue: 1, favorites: 1, spools: 1, config: 1, devices: 1, calibration: 1};
  var STATES = {standby: "Ready", complete: "Print complete", printing: "Printing", paused: "Paused", error: "Error", cancelled: "Print cancelled", busy: "Busy"};
  var stage = null, loading = false, last = "", app = null;
  var ma = Vue.reactive({
    stage: store(KEY) !== "0",
    canStage: !panel, spots: {}, progress: 0,
    L: {humidity: "Humidity", hide: "Hide", show: "Show", picture: "picture", dryer: "Dryer"},
    icon: function (k) { return "#i-" + (k === "printhub" ? "control" : ICONS[k] ? k : "plugin"); },
    groups: function (items) {
      var g = [{key: "main", items: []}, {key: "printhub", items: []}, {key: "spools", items: []}, {key: "config", items: []}, {key: "plugins", items: []}];
      items.forEach(function (it) { g[it.key === "dashboard" ? 0 : it.group === "printhub" ? 1 : it.key === "spools" ? 2 : it.group === "config" ? 3 : 4].items.push(it); });
      return g.filter(function (x) { return x.items.length; });
    },
    title: function (items, tab) { var it = items.find(function (i) { return i.key === tab; }); return it ? it.label : ""; },
    stateLabel: function (s) { return s ? (STATES[s] || s.charAt(0).toUpperCase() + s.slice(1)) : "Ready"; },
    headText: function (h, op, t) {
      if (op) return t(op === "loading" ? "ui.dashboard.load" : "ui.dashboard.unload") + "…";
      if (!h.module_exist) return t("ui.common.offline");
      if (h.load_failed) return t("ui.dashboard.load_failed");
      if (h.material) return h.material;
      return h.filament_at_extruder ? "?" : t("ui.common.empty");
    },
    toggleStage: function () { ma.stage = !ma.stage; store(KEY, ma.stage ? "1" : "0"); Vue.nextTick(sync); },
    pick: pick,
  });
  // A spool opens its slot dialog; a head opens the slot it is fed from, or its own dialog when it is fed by hand.
  function pick(k) {
    var s = app.state, m = /^s(\d+)_(\d+)$/.exec(k);
    if (!m) {
      var h = s.toolheads.find(function (x) { return "h" + x.idx === k; });
      if (!h) return;
      if (h.feeder || h.manual) return app.openHeadPicker(h);
      if (h.ace == null || h.slot == null) return;
      m = [0, h.ace, h.slot];
    }
    var a = s.aces.find(function (x) { return x.idx === +m[1]; }), sl = a && a.slots.find(function (x) { return x.idx === +m[2]; });
    if (sl) app.openPicker(a, sl);
  }
  function snapshot() {
    var s = app.state, ops = app.toolheadOps || {};
    return {
      printing: s.printer_state === "printing", paused: s.printer_state === "paused", progress: ma.progress,
      aces: app.gridAces.map(function (a) {
        return {idx: a.idx, active: a.idx === s.active_device, offline: a.connected === false, drying: !!app.aceDrying(a), feed: a.feed_assist,
          slots: a.slots.map(function (x) { return {idx: x.idx, empty: x.state === "empty", color: x.color || "", pct: app.slotGaugePct(a.idx, x), glow: /glow/i.test(x.subtype || "")}; })};
      }),
      heads: s.toolheads.map(function (h) {
        var on = h.head_source_known || h.filament_at_extruder, op = ops[h.idx] || "";
        return {color: on || op ? h.color || "" : "", from: (h.head_source_known || op) && h.ace != null && h.slot != null ? "s" + h.ace + "_" + h.slot : "", fail: !!h.load_failed, op: op, offline: !h.module_exist};
      }),
    };
  }
  function sync() {
    if (!app || !ma.canStage || !ma.stage || app.tab !== "dashboard" || app.state.mode === "normal") return;
    var view = document.getElementById("maStage"); if (!view || !app.state.aces.length) return;
    if (!stage) {
      if (loading) return; loading = true;
      import("./stage.js?v=b0a7f6bfc1").then(function (m) { return m.createStage(view.querySelector(".ma-pic")); }).then(function (s) {
        stage = s; window.__maStage = s; view.classList.add("ready"); last = ""; sync();
      }).catch(function (e) { console.warn("The picture could not load:", e); ma.canStage = false; });
      return;
    }
    var d = snapshot(), j = JSON.stringify(d);
    if (j !== last) { last = j; stage.update(d); ma.spots = stage.spots(); }
  }
  // Print progress is not part of the page's own state; ask for it only while a print runs and the picture is on screen.
  setInterval(function () {
    if (!app || document.hidden || !ma.stage || app.tab !== "dashboard" || !/^(printing|paused)$/.test(app.state.printer_state)) return;
    fetch("api/print-control").then(function (r) { return r.ok ? r.json() : null; }).then(function (d) { if (d && typeof d.progress === "number") ma.progress = d.progress; }).catch(function () {});
  }, 10000);
  window.$ma = ma;
  window.maBoot = function (proxy) {
    app = proxy; window.__ma = proxy; if (panel) return;
    Vue.watch(function () { return [proxy.tab, proxy.state.mode, ma.stage, JSON.stringify(snapshot())]; }, function () { Vue.nextTick(sync); }, {immediate: true});
  };
})();

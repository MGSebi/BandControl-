/* BandControl UI. Talks to Python through window.pywebview.api; Python pushes state via window.bc. */
"use strict";

const api = () => window.pywebview.api;
let STATIC = null;      // catalog, labels, version (once)
let S = null;           // live state from Python
let cfg = null;         // working copy of config.json
let cfgRev = null;
let page = null;
let saveTimer = null;
const live = {};        // page-specific live updaters

// -- tiny DOM helpers --------------------------------------------------------------------
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "style") el.style.cssText = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const $ = (id) => document.getElementById(id);
function fill(el, ...kids) { el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); return el; }

const ICONS = {
  overview: "M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z",
  setup: "M7 7l10 10-5 5V2l5 5L7 17",
  bindings: "M8 13V5.5a1.5 1.5 0 0 1 3 0V12m0-1.5v-3a1.5 1.5 0 0 1 3 0V12m0-2a1.5 1.5 0 0 1 3 0v2m0 0a1.5 1.5 0 0 1 3 0v3a7 7 0 0 1-7 7h-1a7 7 0 0 1-6-3.4L3.6 14a1.6 1.6 0 0 1 2.6-1.8L8 14",
  commands: "M4 17l6-6-6-6M12 19h8",
  settings: "M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M1 14h6M9 8h6M17 16h6",
  updates: "M21 12a9 9 0 1 1-2.6-6.4L21 8M21 3v5h-5",
  plus: "M12 5v14M5 12h14", trash: "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14", edit: "M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4",
  up: "M12 19V5M5 12l7-7 7 7", down: "M12 5v14M19 12l-7 7-7-7", play: "M7 4.5v15l12.5-7.5z",
  record: "M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
  copy: "M9 9h11v11H9zM5 15H4V4h11v1", check: "M5 12.5l4.5 4.5L19 7.5",
  link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 11v5M12 7.5v.5", search: "M11 18a7 7 0 1 1 0-14 7 7 0 0 1 0 14zM20.5 20.5 16 16",
  close: "M6 6l12 12M18 6 6 18", chevron: "M6 9l6 6 6-6", image: "M3 5h18v14H3zM3 16l5-5 5 5 3-3 5 5M15.5 9.5h.01",
  download: "M12 3v12M7 10l5 5 5-5M5 21h14", battery: "M3 8h15v8H3zM21 11v2M6 11v2",
  hand: "M18 11V6a2 2 0 0 0-4 0M14 10V4a2 2 0 0 0-4 0v6M10 10.5V6a2 2 0 0 0-4 0v8a8 8 0 0 0 16 0v-2a2 2 0 0 0-4 0",
  band: "M4 11a8 5 0 1 0 16 0 8 5 0 1 0-16 0M9 14h6v3H9z", mouse: "M12 3a6 6 0 0 0-6 6v6a6 6 0 0 0 12 0V9a6 6 0 0 0-6-6zM12 7v4",
  pause: "M9 5v14M15 5v14", user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0", usb: "M12 2v14M8 6l4-4 4 4M7 12h10v5a5 5 0 0 1-10 0z",
  sparkle: "M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z",
};
function icon(name, size) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "i");
  if (size) { svg.style.width = size + "px"; svg.style.height = size + "px"; }
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", ICONS[name] || "");
  svg.append(path);
  return svg;
}

/* Gesture glyph: arrow for swipes, dots for taps, a ring for hold; bars show the finger. */
function glyph(gesture, size = 44, active = false) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 44 44");
  svg.setAttribute("class", "glyph");
  svg.style.width = svg.style.height = size + "px";
  const add = (tag, attrs) => { const el = document.createElementNS(ns, tag); for (const k in attrs) el.setAttribute(k, attrs[k]); svg.append(el); return el; };
  const id = "g" + Math.random().toString(36).slice(2);
  const defs = add("defs", {});
  const grad = document.createElementNS(ns, "linearGradient");
  grad.setAttribute("id", id); grad.setAttribute("x1", "0"); grad.setAttribute("y1", "0"); grad.setAttribute("x2", "0"); grad.setAttribute("y2", "1");
  for (const [o, c] of [["0", active ? "rgba(255,255,255,.32)" : "rgba(255,255,255,.16)"], ["1", "rgba(255,255,255,.04)"]]) {
    const st = document.createElementNS(ns, "stop"); st.setAttribute("offset", o); st.setAttribute("stop-color", c); grad.append(st);
  }
  defs.append(grad);
  add("circle", { cx: 22, cy: 22, r: 21, fill: `url(#${id})`, stroke: "rgba(255,255,255,.14)" });
  const ink = { stroke: "#ececf1", "stroke-width": 2.6, "stroke-linecap": "round", "stroke-linejoin": "round", fill: "none" };
  if (gesture.startsWith("swipe_")) {
    const rot = { right: 0, down: 90, left: 180, up: 270 }[gesture.slice(6)];
    const g = add("g", { transform: `rotate(${rot} 22 22)` });
    for (const d of ["M13 22h17", "M24 16l6 6-6 6"]) { const p = document.createElementNS(ns, "path"); p.setAttribute("d", d); for (const k in ink) p.setAttribute(k, ink[k]); g.append(p); }
  } else {
    const [finger, kind] = gesture.split("_");
    if (kind === "tap") add("circle", { cx: 22, cy: 24, r: 3.6, fill: "#ececf1" });
    if (kind === "doubletap") { add("circle", { cx: 17, cy: 24, r: 3.4, fill: "#ececf1" }); add("circle", { cx: 27, cy: 24, r: 3.4, fill: "#ececf1" }); }
    if (kind === "hold") { add("circle", { cx: 22, cy: 24, r: 3.4, fill: "#ececf1" }); add("path", { ...ink, "stroke-width": 2, d: "M22 15.5a8.5 8.5 0 1 1-8.2 6.3" }); }
    const bars = finger === "index" ? [22] : [19.5, 24.5];
    for (const x of bars) add("path", { d: `M${x} 9.5v4`, stroke: "rgba(236,236,241,.55)", "stroke-width": 2, "stroke-linecap": "round" });
  }
  return svg;
}

// -- labels ---------------------------------------------------------------------------------
function formatCombo(combo) {
  return combo.toLowerCase().replace(/\s/g, "").split("+").filter(Boolean)
    .map((p) => STATIC.key_labels[p] || (p.length <= 3 ? p.toUpperCase() : p[0].toUpperCase() + p.slice(1))).join(" + ");
}
function describe(value, noneLabel = "Nichts") {
  if (!value || value === "none") return noneLabel;
  if (STATIC.actions[value]) return STATIC.actions[value];
  if (value.startsWith("keys:")) return formatCombo(value.slice(5));
  if (value.startsWith("cmd:")) { const c = cfg.commands[value.slice(4)]; return c ? "Befehl: " + (c.name || value.slice(4)) : "Befehl fehlt"; }
  if (value.startsWith("profile:")) { const p = cfg.profiles[value.slice(8)]; return p ? "Profil: " + (p.label || value.slice(8)) : "Profil fehlt"; }
  return value;
}
const gestureLabel = (g) => (STATIC.gestures.find((x) => x[0] === g) || [g, g])[1];
const profileLabel = (pid) => (cfg.profiles[pid] || {}).label || pid;

function effectiveBinding(profile, cursor, gesture) {
  const everywhere = cfg.everywhere;
  if (cursor) return gesture === "middle_hold" ? (everywhere.middle_hold || "none") : (cfg.mouse_mode[gesture] || "none");
  if ((everywhere[gesture] || "none") !== "none") return everywhere[gesture];
  return (cfg.profiles[profile] || {})[gesture] || "none";
}

// -- state from Python ----------------------------------------------------------------------
window.bc = {
  push(state) { applyState(state); },
  gesture(name) { onGesture(name); },
  show(p) { if (p) go(p); },
  repair() { go("setup"); askRepair(); },
  toast(text) { toast(text); },
};

function applyState(state) {
  const first = S === null;
  S = state;
  if (state.config && state.rev !== cfgRev) {
    const external = cfgRev !== null;
    cfg = structuredClone(state.config);
    cfgRev = state.rev;
    if (external && !first && page && !document.querySelector(".overlay")) render(true);
  }
  document.body.className = "s-" + state.state;
  $("sideState").textContent = state.title;
  $("sideDetail").textContent = state.side_detail;
  renderSideUpdate();
  const updates = document.querySelector('.nav-item[data-page="updates"] .badge');
  if (updates) updates.hidden = !state.update;
  if (!first && live[page]) live[page]();
}

function save(delay = 250) {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(async () => {
    saveTimer = null;
    const result = await api().save_config(cfg);
    cfgRev = result.rev;
    cfg = result.config;
    if (result.problems && result.problems.length) toast(result.problems[0]);
  }, delay);
}
function flushSave() { if (saveTimer) { clearTimeout(saveTimer); saveTimer = null; return api().save_config(cfg).then((r) => { cfgRev = r.rev; cfg = r.config; }); } }

let toastTimer = null;
function toast(text) {
  const el = $("toast");
  el.textContent = text;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
}

// -- shared controls ----------------------------------------------------------------------
function seg(values, current, onPick) {
  const wrap = h("div", { class: "seg" });
  const thumb = h("div", { class: "thumb" });
  wrap.append(thumb);
  const buttons = values.map(([value, label]) => {
    const b = h("button", { class: value === current ? "on" : "", onclick: () => { set(value); onPick(value); } }, label);
    b.dataset.value = value;
    wrap.append(b);
    return b;
  });
  function set(value) {
    for (const b of buttons) b.classList.toggle("on", b.dataset.value === value);
    requestAnimationFrame(place);
  }
  function place() {
    const on = buttons.find((b) => b.classList.contains("on"));
    if (!on) { thumb.style.width = "0"; return; }
    thumb.style.width = on.offsetWidth + "px";
    thumb.style.transform = `translateX(${on.offsetLeft}px)`;
  }
  wrap.set = set;
  new ResizeObserver(place).observe(wrap);
  requestAnimationFrame(place);
  return wrap;
}

function toggle(label, checked, onChange, disabled) {
  const input = h("input", { type: "checkbox" });
  input.checked = !!checked;
  input.disabled = !!disabled;
  input.addEventListener("change", () => onChange(input.checked));
  const el = h("label", { class: "switch" }, input, h("span", { class: "track" }), label ? h("span", {}, label) : null);
  el.input = input;
  return el;
}

function btn(label, onClick, kind = "", iconName = null, extra = {}) {
  const cls = ["btn", kind, !label && iconName ? "icon" : ""].filter(Boolean).join(" ");
  return h("button", { class: cls, onclick: onClick, ...extra }, iconName ? icon(iconName) : null, label || null);
}

function range(min, max, step, value, onInput) {
  const el = h("input", { type: "range", min, max, step });
  el.value = value;
  const paint = () => el.style.setProperty("--p", ((el.value - min) / (max - min)) * 100 + "%");
  el.addEventListener("input", () => { paint(); onInput(Number(el.value)); });
  paint();
  return el;
}

function head(title, text, ...right) {
  return h("div", { class: "page-head" }, h("div", {}, h("h1", {}, title), h("p", {}, text)), right.length ? h("div", { class: "row" }, ...right) : null);
}

// -- modal dialogs --------------------------------------------------------------------------
function modal(build, { wide = false } = {}) {
  return new Promise((resolve) => {
    const overlay = h("div", { class: "overlay" });
    const dialog = h("div", { class: "dialog glass" + (wide ? " wide" : "") });
    overlay.append(dialog);
    let closed = false;
    const close = (value) => {
      if (closed) return;
      closed = true;
      document.removeEventListener("keydown", onKey, true);
      overlay.style.transition = "opacity .2s"; overlay.style.opacity = "0";
      setTimeout(() => overlay.remove(), 180);
      resolve(value);
    };
    const onKey = (e) => { if (e.key === "Escape" && !dialog.capturing) { e.preventDefault(); close(null); } };
    document.addEventListener("keydown", onKey, true);
    overlay.addEventListener("mousedown", (e) => { if (e.target === overlay) close(null); });
    build(dialog, close);
    $("modalRoot").append(overlay);
    const focus = dialog.querySelector("[autofocus]");
    if (focus) setTimeout(() => focus.focus(), 60);
  });
}

function confirmBox(title, text, ok = "OK", danger = false) {
  return modal((d, close) => {
    d.append(h("h2", {}, title), h("div", { class: "body" }, text),
      h("div", { class: "buttons" }, btn("Abbrechen", () => close(false), "ghost"), btn(ok, () => close(true), danger ? "danger" : "primary", null, { autofocus: true })));
  });
}
function infoBox(title, text) {
  return modal((d, close) => d.append(h("h2", {}, title), h("div", { class: "body" }, text), h("div", { class: "buttons" }, btn("OK", () => close(true), "primary", null, { autofocus: true }))));
}
function promptBox(title, text, initial = "", ok = "OK") {
  return modal((d, close) => {
    const input = h("input", { class: "text", style: "width:100%;margin-top:14px", autofocus: true });
    input.value = initial;
    const accept = () => { const v = input.value.trim(); if (v) close(v); };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") accept(); });
    d.append(h("h2", {}, title), h("div", { class: "body" }, text), input,
      h("div", { class: "buttons" }, btn("Abbrechen", () => close(null), "ghost"), btn(ok, accept, "primary")));
    setTimeout(() => input.select(), 80);
  });
}

const MODS = ["ctrl", "win", "alt", "shift"];
function keyName(e) {
  const map = { Control: "ctrl", Shift: "shift", Alt: "alt", AltGraph: "alt", Meta: "win", OS: "win", Enter: "enter", Escape: "esc", " ": "space",
    Tab: "tab", Backspace: "backspace", Delete: "delete", Insert: "insert", Home: "home", End: "end", PageUp: "pageup", PageDown: "pagedown",
    ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", PrintScreen: "printscreen", "+": "plus", "-": "minus", ",": "comma", ".": "period",
    MediaPlayPause: "media_play_pause", MediaTrackNext: "media_next", MediaTrackPrevious: "media_prev", AudioVolumeUp: "volume_up", AudioVolumeDown: "volume_down", AudioVolumeMute: "volume_mute" };
  if (map[e.key]) return map[e.key];
  if (/^F\d{1,2}$/.test(e.key)) return e.key.toLowerCase();
  if (/^Digit\d$/.test(e.code)) return e.code.slice(5);
  if (/^Key[A-Z]$/.test(e.code) && /^[a-z]$/i.test(e.key)) return e.key.toLowerCase();
  if (/^[a-z0-9]$/i.test(e.key)) return e.key.toLowerCase();
  return null;
}
function recordKeys(initial = "") {
  return modal((d, close) => {
    d.capturing = true;
    let held = [], combo = initial ? initial.split("+") : [];
    const display = h("div", { class: "keys-display listening" });
    const field = h("input", { class: "text", style: "flex:1", placeholder: "z. B. ctrl+shift+t" });
    const error = h("div", { style: "color:var(--err);font-size:12.5px;min-height:18px;margin-top:6px" });
    const text = () => [...MODS.filter((m) => combo.includes(m)), ...combo.filter((k) => !MODS.includes(k))].join("+");
    const paint = () => {
      fill(display, ...(combo.length ? formatCombo(text()).split(" + ").map((k) => h("kbd", {}, k)) : [h("span", { class: "faint" }, "Tasten drücken …")]));
      if (document.activeElement !== field) field.value = text();
    };
    const onDown = (e) => {
      if (e.target === field) return;
      e.preventDefault(); e.stopPropagation();
      const name = keyName(e);
      if (!name) return;
      if (!held.length) combo = [];
      if (!held.includes(name)) held.push(name);
      if (!combo.includes(name)) combo.push(name);
      error.textContent = "";
      paint();
    };
    const onUp = (e) => { const name = keyName(e); held = held.filter((k) => k !== name); };
    d.addEventListener("keydown", onDown);
    d.addEventListener("keyup", onUp);
    d.tabIndex = -1;
    field.addEventListener("input", () => { combo = field.value.toLowerCase().replace(/\s/g, "").split("+").filter(Boolean); paint(); });
    const accept = async () => {
      const value = field.value.trim().toLowerCase().replace(/\s/g, "");
      const problem = await api().check_combo(value);
      if (problem) { error.textContent = problem; return; }
      close(value);
    };
    d.append(h("h2", {}, "Tastenkombination aufnehmen"),
      h("div", { class: "body" }, "Drück die gewünschten Tasten gleichzeitig. Kombinationen, die Windows selbst abfängt (z. B. mit der Win-Taste), kannst du unten auch eintippen – z. B. win+shift+s."),
      display, h("div", { class: "row", style: "margin-top:14px" }, field), error,
      h("div", { class: "buttons" }, btn("Abbrechen", () => close(null), "ghost"), btn("Übernehmen", accept, "primary")));
    paint();
    setTimeout(() => d.focus(), 60);
    d.addEventListener("mousedown", (e) => { if (e.target !== field && !e.target.closest("button")) setTimeout(() => d.focus(), 0); });
  });
}

function pickAction(current, noneLabel = "Nichts") {
  return modal((d, close) => {
    const search = h("input", { class: "text", style: "flex:1", placeholder: "Suchen …", autofocus: true });
    const list = h("div", { class: "pick-list" });
    const groups = [["", [["none", noneLabel]]]];
    if (current.startsWith("keys:")) groups[0][1].push([current, "Tasten: " + formatCombo(current.slice(5))]);
    const commands = Object.entries(cfg.commands).map(([id, c]) => ["cmd:" + id, c.name || id]);
    if (commands.length) groups.push(["Eigene Befehle", commands]);
    for (const [name, items] of STATIC.groups) groups.push([name, items]);
    groups.push(["Profil wählen", Object.keys(cfg.profiles).map((pid) => ["profile:" + pid, `Zu Profil „${profileLabel(pid)}“ wechseln`])]);
    const rows = [];
    for (const [group, items] of groups) {
      const header = group ? h("div", { class: "label pick-group" }, group) : null;
      if (header) list.append(header);
      for (const [value, label] of items) {
        const row = h("button", { class: "pick-item" + (value === current ? " on" : ""), onclick: () => close(value) },
          h("span", { class: "check" }, value === current ? icon("check", 16) : null), label);
        row.dataset.search = (label + " " + group + " " + value).toLowerCase();
        list.append(row);
        rows.push([row, header]);
      }
    }
    search.addEventListener("input", () => {
      const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
      const visible = new Set();
      for (const [row, header] of rows) {
        const show = words.every((w) => row.dataset.search.includes(w));
        row.hidden = !show;
        if (show && header) visible.add(header);
      }
      for (const header of list.querySelectorAll(".pick-group")) header.hidden = !visible.has(header);
    });
    search.addEventListener("keydown", (e) => { if (e.key === "Enter") { const first = rows.find(([r]) => !r.hidden); if (first) first[0].click(); } });
    d.append(h("div", { class: "row" }, h("h2", { style: "flex:1" }, "Aktion wählen"), btn("", () => close(null), "ghost", "close")),
      h("div", { class: "row", style: "margin-top:14px" }, search, btn("Eigene Tasten …", async () => {
        const combo = await recordKeys(current.startsWith("keys:") ? current.slice(5) : "");
        if (combo) close("keys:" + combo);
      }, "", "record")), list);
    setTimeout(() => { const on = list.querySelector(".on"); if (on) on.scrollIntoView({ block: "center" }); }, 50);
  }, { wide: true });
}

// -- navigation -------------------------------------------------------------------------------
const PAGES = [
  ["overview", "Übersicht", "overview"], ["setup", "Einrichtung", "setup"], ["bindings", "Belegung", "bindings"],
  ["commands", "Befehle", "commands"], ["settings", "Einstellungen", "settings"], ["updates", "Updates & Info", "updates"],
];
function buildNav() {
  const nav = $("nav");
  for (const [key, label, ic] of PAGES) {
    const item = h("button", { class: "nav-item", onclick: () => go(key) }, icon(ic), label, key === "updates" ? h("span", { class: "badge", hidden: true }, "Neu") : null);
    item.dataset.page = key;
    nav.append(item);
  }
}
async function go(key) {
  if (saveTimer) await flushSave();
  page = key;
  for (const item of document.querySelectorAll(".nav-item")) item.classList.toggle("active", item.dataset.page === key);
  const active = document.querySelector(`.nav-item[data-page="${key}"]`);
  $("navThumb").style.transform = `translateY(${active.offsetTop}px)`;
  render();
}
function render(keepScroll = false) {
  const main = $("main");
  const scroll = main.scrollTop;
  const el = $("page");
  fill(el);
  el.style.animation = "none"; void el.offsetWidth; el.style.animation = keepScroll ? "none" : "";
  delete live[page];
  ({ overview, setup, bindings, commands, settings, updates })[page](el);
  if (keepScroll) main.scrollTop = scroll; else main.scrollTop = 0;
  if (live[page]) live[page]();
}

function renderSideUpdate() {
  const box = $("sideUpdate");
  const u = S.update;
  box.hidden = !u;
  if (!u) return;
  const busy = S.update_busy;
  fill(box, h("b", {}, `Update ${u.version} verfügbar`),
    h("small", {}, busy ? (S.update_status || "Wird geladen …") : "Ein Klick – BandControl startet danach neu."),
    busy ? h("div", { class: "progress", style: "margin-top:10px" }, h("div", { style: `width:${Math.round((S.update_progress || 0) * 100)}%` }))
      : btn("Jetzt aktualisieren", installUpdate, "primary small", "download", { disabled: !STATIC.can_install }));
}

async function installUpdate() {
  if (!STATIC.can_install) { toast("Updates gehen nur in der installierten Version."); return; }
  const result = await api().install_update();
  if (result && result.error) infoBox("Update nicht möglich", result.error);
}

// -- pages ------------------------------------------------------------------------------------
function overview(el) {
  const banner = h("div", { class: "glass banner" }, h("div", { class: "icon-bubble" }, icon("sparkle")),
    h("div", { style: "flex:1" }, h("h3", {}, "Noch nicht eingerichtet"), h("div", { class: "sub" }, "In drei Schritten zum ersten Wisch: USB-Stick vorbereiten, mit Meta anmelden, Band koppeln.")),
    btn("Einrichtung starten", () => go("setup"), "primary"));

  const img = h("img", { src: S.band_photo || "band.png", alt: "Meta Neural Band", draggable: "false" });
  const led = h("div", { class: "led" });
  const photo = h("div", { class: "photo" + (S.band_photo ? " custom" : "") }, img, S.band_photo ? null : led);
  if (!S.band_photo) { led.style.left = STATIC.led[0] * 100 + "%"; led.style.top = STATIC.led[1] * 100 + "%"; }

  const title = h("div", { class: "status-title" }, h("span", { class: "dot live" }), h("span", {}));
  const detail = h("div", { class: "status-detail" });
  const chips = h("div", { class: "chips" });
  const profileSeg = h("div");
  const mouse = toggle("Maus-Modus", S.cursor, (on) => api().set_cursor(on));
  const pause = toggle("Pausieren", S.paused, (on) => api().set_paused(on));
  const gIcon = h("div", {});
  const gText = h("div", { class: "big" }, "Noch keine");
  const aText = h("div", { class: "big" }, "Noch keine");
  const mapTitle = h("h3", {});
  const grid = h("div", { class: "mapping-grid" });

  el.append(head("Übersicht", "Status deines Neural Bands und die aktuelle Belegung."), h("div", { class: "stack" },
    banner,
    h("div", { class: "glass hero" }, h("div", { class: "stage" }, h("div", { class: "halo" }), photo),
      h("div", { class: "status-block" }, title, detail, chips, h("div", { class: "label" }, "Profil"), profileSeg, h("div", { class: "toggles" }, mouse, pause))),
    h("div", { class: "grid2" },
      h("div", { class: "glass card" }, h("div", { class: "label" }, "Letzte Geste"), h("div", { class: "activity" }, gIcon, gText)),
      h("div", { class: "glass card" }, h("div", { class: "label" }, "Letzte Aktion"), h("div", { class: "activity" }, h("div", { class: "icon-bubble" }, icon("sparkle")), aText))),
    h("div", { class: "glass card" }, h("div", { class: "row" }, mapTitle, h("div", { class: "spacer" }), btn("Bearbeiten", () => go("bindings"), "", "edit")), grid)));

  let segKey = null, mapKey = null;
  live.overview = () => {
    banner.hidden = S.setup.paired;
    title.lastChild.textContent = S.title;
    detail.textContent = S.detail;
    fill(chips, 
      h("span", { class: "chip" }, icon("battery"), S.battery == null ? "Akku –" : `Akku ${S.battery} %${S.charging ? " · lädt" : ""}`),
      h("span", { class: "chip" }, icon("hand"), `Hand: ${S.hand === "left" ? "Links" : "Rechts"}${cfg.hand === "auto" ? " (auto)" : ""}`),
      S.setup.band_name ? h("span", { class: "chip" }, icon("band"), S.setup.band_name) : null);
    const profiles = Object.keys(cfg.profiles).map((pid) => [pid, profileLabel(pid)]);
    const key = JSON.stringify(profiles);
    if (key !== segKey) { segKey = key; fill(profileSeg, seg(profiles, S.profile, (pid) => api().set_profile(pid))); }
    else profileSeg.firstChild.set(S.profile);
    mouse.input.checked = S.cursor; mouse.input.disabled = !S.connected || S.paused;
    pause.input.checked = S.paused;
    if (S.last_action) aText.textContent = S.last_action;
    if (S.last_gesture && gText.dataset.g !== S.last_gesture) {
      gText.dataset.g = S.last_gesture; gText.textContent = gestureLabel(S.last_gesture); fill(gIcon, glyph(S.last_gesture, 44, true));
    }
    const mk = cfgRev + S.profile + S.cursor;
    if (mk !== mapKey) {
      mapKey = mk;
      mapTitle.textContent = S.cursor ? "Belegung · Maus-Modus" : "Belegung · " + profileLabel(S.profile);
      const gestures = S.cursor ? STATIC.mouse_gestures : STATIC.gestures.map((g) => g[0]);
      fill(grid, ...gestures.map((g) => {
        const action = effectiveBinding(S.profile, S.cursor, g);
        return h("div", { class: "map-cell" }, glyph(g, 34), h("div", {}, h("div", { class: "g" }, gestureLabel(g)), h("div", { class: "a" + (action === "none" ? " none" : "") }, describe(action, "—"))));
      }));
      if (S.cursor) grid.append(h("div", { class: "faint", style: "grid-column:1/-1;margin-top:6px;font-size:12.5px" }, "Zeigefinger = Linksklick (halten = ziehen) · Mittelfinger = Rechtsklick · Mittelfinger halten = Maus aus"));
    }
  };
}

function setup(el) {
  const mk = (n, titleText, text) => {
    const num = h("div", { class: "num" }, String(n));
    const state = h("div", { class: "state" }, h("span", { class: "dot" }), h("span", {}));
    const actions = h("div", { class: "actions" });
    const box = h("div", { class: "glass step" }, num, h("div", {}, h("h3", {}, titleText), h("div", { class: "sub" }, text), state, actions));
    box.set = (done, label, color, buttons, key) => {
      box.classList.toggle("done", !!done);
      num.textContent = done ? "✓" : String(n);
      state.firstChild.style.background = color;
      state.firstChild.style.boxShadow = `0 0 10px ${color}`;
      state.lastChild.textContent = label;
      if (actions.dataset.key !== key) { actions.dataset.key = key; fill(actions, ...buttons); }
    };
    return box;
  };
  const usb = mk(1, "USB-Bluetooth-Stick", "Das Band nutzt einen Bluetooth-Kanal, den Windows Programmen nicht anbietet. BandControl übernimmt deshalb einen eigenen USB-Stick (Realtek RTL8761B, z. B. TP-Link UB500). Das eingebaute Bluetooth bleibt unberührt. Der Stick braucht einmalig den WinUSB-Treiber (mit Zadig).");
  const meta = mk(2, "Mit Meta anmelden", "Das Band akzeptiert nur Geräte, die über ein Meta-Konto als Besitzer eingetragen sind. Die Anmeldung läuft auf der echten Meta-Seite in einem eigenen Anmeldefenster.");
  const pair = mk(3, "Band koppeln", "");
  pair.querySelector(".sub").replaceWith(h("ol", { class: "steps-list" },
    h("li", {}, "Band zurücksetzen (beim ersten Mal empfohlen): Knopf ca. 16 Sekunden halten."),
    h("li", {}, "Danach den Knopf ca. 3 Sekunden halten, bis die LED blinkt."),
    h("li", {}, "Band in die Nähe des USB-Sticks legen. Das Koppeln dauert ca. 10–30 Sekunden.")));
  const note = h("div", { class: "glass card" }, h("h3", {}, "Gut zu wissen"), h("div", { class: "sub" },
    "BandControl ist inoffiziell und nutzt das von Kinesis nachgebaute Protokoll. Ein Firmware-Update von Meta kann es jederzeit stören. Nach dem Koppeln gehört das Band diesem PC. Für die Meta AI App oder eine Brille musst du es zurücksetzen und dort neu koppeln."));
  el.append(head("Einrichtung", "Einmalig: USB-Stick vorbereiten, mit Meta anmelden und das Band koppeln."), h("div", { class: "stack" }, usb, meta, pair, note));

  const zadig = () => infoBox("Stick auf WinUSB umstellen",
    "1. Den USB-Bluetooth-Stick einstecken (z. B. TP-Link UB500 oder ASUS USB-BT500).\n2. Zadig herunterladen und starten.\n3. Im Menü Options → List All Devices aktivieren.\n4. Den Stick auswählen. Beim TP-Link UB500 steht dort die USB ID 2357 0604. Nicht das eingebaute Bluetooth wählen! Im Zweifel den Stick ab- und anstecken und schauen, welcher Eintrag verschwindet.\n5. Als Treiber WinUSB wählen und auf Replace Driver klicken.\n\nBandControl findet den Stick danach innerhalb weniger Sekunden von selbst.");
  live.setup = () => {
    const s = S.setup;
    usb.set(s.usb_ok, s.usb_detail, s.usb_ok ? "var(--ok)" : s.usb_ok === null ? "var(--info)" : "var(--err)",
      [btn("Zadig herunterladen", () => api().open_url("https://zadig.akeo.ie/"), s.usb_ok ? "" : "primary", "link"), btn("Anleitung", zadig, "", "info")], "u" + s.usb_ok);
    if (s.signing_in) meta.set(false, "Warte auf die Anmeldung im Anmeldefenster …", "var(--info)", [btn("Abbrechen", () => api().cancel_sign_in(), "", "close")], "signing");
    else if (s.signed_in) meta.set(true, "Angemeldet", "var(--ok)", [btn("Abmelden", signOut, "ghost")], "in");
    else if (s.paired) meta.set(true, "Nicht mehr nötig – das Band ist bereits gekoppelt", "var(--ok)", [btn("Erneut anmelden", signIn, "ghost")], "paired");
    else meta.set(false, "Nicht angemeldet", "var(--off)", [btn("Mit Meta anmelden", signIn, "primary", "user")], "out");
    if (s.paired) pair.set(true, `Gekoppelt mit ${s.band_name || "Neural Band"} · ${S.connected ? "verbunden" : S.detail}`, S.connected ? "var(--ok)" : "var(--warn)", [btn("Band neu koppeln …", askRepair, "danger")], "paired");
    else if (s.signed_in) pair.set(false, S.detail, S.state === "error" ? "var(--err)" : "var(--info)", [], "ready");
    else pair.set(false, "Erst Schritt 2 abschließen", "var(--off)", [], "wait");
  };
}

async function signIn() {
  const ok = await confirmBox("Mit Meta anmelden",
    "Gleich öffnet sich ein Anmeldefenster mit der echten Meta-Seite (auth.meta.com). Melde dich dort an – auch wenn du im Browser schon angemeldet bist, fragt Meta hier noch einmal nach.\n\nDein Passwort geht nur an Meta. BandControl bekommt nur ein Sitzungs-Token, das verschlüsselt auf diesem PC gespeichert wird. Nach dem Bestätigen schließt sich das Fenster von selbst.",
    "Zur Anmeldung");
  if (!ok) return;
  const result = await api().sign_in();
  if (result.ok) infoBox("Angemeldet", "Fertig! Bring das Band jetzt in den Kopplungsmodus:\n\n1. Knopf ca. 16 Sekunden halten (zurücksetzen).\n2. Knopf ca. 3 Sekunden halten, bis die LED blinkt.");
  else if (result.error && result.error !== "Anmeldung abgebrochen.") infoBox("Anmeldung fehlgeschlagen", result.error);
}
async function signOut() {
  if (await confirmBox("Abmelden", "Die gespeicherte Meta-Sitzung wird gelöscht. Ein bereits gekoppeltes Band funktioniert weiter.", "Abmelden")) api().sign_out();
}
async function askRepair() {
  if (!(await confirmBox("Band neu koppeln", "BandControl vergisst das Band und koppelt es neu. Danach:\n\n1. Band zurücksetzen: Knopf ca. 16 Sekunden halten.\n2. Knopf ca. 3 Sekunden halten, bis die LED blinkt.\n\nFalls nötig, meldest du dich vorher noch einmal bei Meta an.", "Neu koppeln", true))) return;
  await api().reset_band();
  if (!S.setup.signed_in) signIn();
}

let bindScope = null;
function bindings(el) {
  if (!bindScope || (bindScope.startsWith("profile:") && !cfg.profiles[bindScope.slice(8)])) bindScope = "profile:" + (cfg.profiles[S.profile] ? S.profile : Object.keys(cfg.profiles)[0]);
  const pid = bindScope.startsWith("profile:") ? bindScope.slice(8) : null;
  const scopes = [...Object.keys(cfg.profiles).map((p) => ["profile:" + p, profileLabel(p)]), ["everywhere", "Überall"], ["mouse", "Maus-Modus"]];
  const section = () => (pid ? cfg.profiles[pid] : bindScope === "everywhere" ? cfg.everywhere : cfg.mouse_mode);
  const noneLabel = bindScope === "everywhere" ? "— (Profil entscheidet)" : "Nichts";
  const gestures = bindScope === "mouse" ? STATIC.mouse_gestures : STATIC.gestures.map((g) => g[0]);

  const hint = pid ? "Gilt, wenn dieses Profil aktiv ist. Belegungen unter „Überall“ haben Vorrang."
    : bindScope === "everywhere" ? "Gilt in jedem Profil, außer bei „— (Profil entscheidet)“. Mittelfinger halten gilt auch im Maus-Modus."
      : "Der Unterarm bewegt den Zeiger. Zeigefinger = Linksklick (halten = ziehen), Mittelfinger = Rechtsklick – diese sind fest belegt.";
  const tools = pid ? h("div", { class: "row" },
    btn("Umbenennen", renameProfile, "ghost small", "edit"), btn("Duplizieren", duplicateProfile, "ghost small", "copy"),
    btn(cfg.start_profile === pid ? "Startprofil" : "Als Startprofil", () => { cfg.start_profile = pid; save(0); render(true); }, "ghost small", "check", { disabled: cfg.start_profile === pid }),
    btn("Löschen", deleteProfile, "ghost small", "trash")) : null;

  const list = h("div", { class: "glass bind-list" });
  const rows = {};
  for (const g of gestures) {
    const [, label, gHint] = STATIC.gestures.find((x) => x[0] === g);
    const value = section()[g] || "none";
    const override = pid && (cfg.everywhere[g] || "none") !== "none" ? cfg.everywhere[g] : null;
    const text = override ? h("span", { class: "inherit" }, describe(override), h("span", { class: "tag" }, "Überall"))
      : h("span", { class: value === "none" ? "none" : "" }, describe(value, noneLabel));
    const row = h("div", { class: "bind-row" }, glyph(g, 42), h("div", {}, h("div", { class: "name" }, label), h("div", { class: "hint" }, gHint)),
      h("button", { class: "picker-btn", onclick: () => pick(g, override) }, text, icon("chevron")));
    rows[g] = row;
    list.append(row);
  }
  if (pid) {
    const dial = seg(STATIC.dial_modes, cfg.profiles[pid].dial || "none", (mode) => { cfg.profiles[pid].dial = mode; save(0); });
    list.append(h("div", { class: "divider" }), h("div", { class: "bind-row" }, h("div", { class: "icon-bubble" }, icon("record")),
      h("div", {}, h("div", { class: "name" }, "Pinch + Drehen"), h("div", { class: "hint" }, "Zeigefinger halten und Handgelenk drehen")), h("div", {}, dial)));
  }
  async function pick(g, override) {
    if (override) {
      if (await confirmBox("Unter „Überall“ belegt", `„${gestureLabel(g)}“ ist unter „Überall“ belegt und gilt damit in jedem Profil. Dort ändern?`, "Zu „Überall“")) { bindScope = "everywhere"; render(true); }
      return;
    }
    const value = await pickAction(section()[g] || "none", noneLabel);
    if (value === null || value === undefined) return;
    section()[g] = value;
    save(0);
    render(true);
  }
  async function renameProfile() {
    const name = await promptBox("Profil umbenennen", "Neuer Name:", profileLabel(pid), "Umbenennen");
    if (!name) return;
    cfg.profiles[pid].label = uniqueLabel(name.slice(0, 30), pid);
    save(0); render(true);
  }
  function duplicateProfile() {
    const copy = structuredClone(cfg.profiles[pid]);
    copy.label = uniqueLabel(profileLabel(pid) + " (Kopie)");
    const id = newId(copy.label, cfg.profiles);
    cfg.profiles[id] = copy;
    bindScope = "profile:" + id;
    save(0); render(true);
  }
  async function deleteProfile() {
    if (Object.keys(cfg.profiles).length <= 1) { infoBox("Profil löschen", "Das letzte Profil kann nicht gelöscht werden."); return; }
    if (!(await confirmBox("Profil löschen", `Profil „${profileLabel(pid)}“ wirklich löschen?`, "Löschen", true))) return;
    delete cfg.profiles[pid];
    if (cfg.start_profile === pid) cfg.start_profile = Object.keys(cfg.profiles)[0];
    bindScope = null;
    save(0); render(true);
  }

  el.append(head("Belegung", "Lege fest, was jede Geste tut – pro Profil, überall oder im Maus-Modus.", btn("Neues Profil", newProfile, "", "plus")),
    h("div", { class: "toolbar" }, seg(scopes, bindScope, (s) => { bindScope = s; render(true); })),
    h("div", { class: "toolbar" }, h("div", { class: "muted", style: "flex:1;font-size:13px" }, hint), tools),
    h("div", { class: "stack" }, list, h("div", { class: "glass card" }, h("h3", {}, "So funktionieren die Gesten"), h("div", { class: "sub" },
      "Wischen: Daumen über die Seite des Zeigefingers streichen. Tippen: Daumen kurz an Zeige- oder Mittelfinger. Halten: Daumen am Mittelfinger ca. 1 Sekunde halten. Pinch + Drehen: Zeigefinger halten und das Handgelenk drehen. Mach eine Geste – die passende Zeile leuchtet kurz auf."))));
  live.bindings_rows = rows;
}

async function newProfile() {
  const name = await promptBox("Neues Profil", "Wie soll das Profil heißen? (z. B. „Spiele“ oder „Musik“)", "", "Anlegen");
  if (!name) return;
  const label = uniqueLabel(name.slice(0, 30));
  const id = newId(label, cfg.profiles);
  const profile = { label, dial: "none" };
  for (const [g] of STATIC.gestures) if (g !== "middle_hold" && g !== "middle_doubletap") profile[g] = "none";
  cfg.profiles[id] = profile;
  bindScope = "profile:" + id;
  save(0);
  if (page === "bindings") render(true); else go("bindings");
}
function uniqueLabel(text, skip) {
  const taken = new Set(Object.entries(cfg.profiles).filter(([id]) => id !== skip).map(([id, p]) => p.label || id).concat(["Überall", "Maus-Modus"]));
  let candidate = text, n = 2;
  while (taken.has(candidate)) candidate = `${text} ${n++}`;
  return candidate;
}
function newId(name, existing) {
  let base = name.toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss").replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 24) || "eintrag";
  let id = base;
  while (id in existing) id = base + "_" + Math.random().toString(16).slice(2, 6);
  return id;
}

let cmdSelected = null;
function commands(el) {
  const ids = Object.keys(cfg.commands);
  if (!ids.includes(cmdSelected)) cmdSelected = ids[0] || null;
  const list = h("div", { class: "glass cmd-list" },
    h("div", { class: "row", style: "padding:4px 4px 10px" }, h("h3", { style: "flex:1" }, "Deine Befehle"), btn("", newCommand, "small", "plus")),
    ...ids.map((id) => {
      const b = h("button", { class: "cmd-item" + (id === cmdSelected ? " on" : ""), onclick: () => { cmdSelected = id; render(true); } }, cfg.commands[id].name || id);
      b.dataset.id = id;
      return b;
    }),
    ids.length ? null : h("div", { class: "faint", style: "padding:8px 10px" }, "Noch keine Befehle. Mit + anlegen."));
  const editor = h("div", { class: "glass card" });
  el.append(head("Befehle", "Eigene Befehle aus mehreren Schritten – danach unter „Belegung“ auf eine Geste legen."), h("div", { class: "cmd-layout" }, list, editor));
  if (!cmdSelected) {
    editor.append(h("h3", {}, "Noch kein Befehl"), h("div", { class: "sub" }, "Leg links mit + deinen ersten Befehl an. Beispiele: ein Programm starten, eine Webseite öffnen, eine E-Mail-Signatur tippen oder mehrere Tastenkürzel hintereinander mit kurzen Pausen."));
    return;
  }
  const cmd = cfg.commands[cmdSelected];
  const id = cmdSelected;
  const name = h("input", { class: "text", style: "width:100%;margin-top:8px", placeholder: "Name" });
  name.value = cmd.name || "";
  name.addEventListener("input", () => {
    if (!name.value.trim()) return;
    cmd.name = name.value.trim().slice(0, 40);
    const item = list.querySelector(`.cmd-item[data-id="${id}"]`);
    if (item) item.textContent = cmd.name;
    save(400);
  });
  const steps = h("div", { style: "margin-top:10px" });
  const drawSteps = () => {
    fill(steps, ...cmd.steps.map((step, i) => stepBox(step, i)));
    if (!cmd.steps.length) steps.append(h("div", { class: "faint" }, "Keine Schritte."));
  };
  function stepBox(step, i) {
    const type = h("select", { onchange: () => {
      step.type = type.value; step.value = { click: "left", wait: "300" }[type.value] || ""; step.args = "";
      save(0); drawSteps();
    } }, ...STATIC.step_types.map(([k, label]) => { const o = h("option", { value: k }, label); if (k === step.type) o.selected = true; return o; }));
    const err = h("div", { class: "err", hidden: true });
    const check = async () => {
      const problem = String(step.value || "").trim() || step.type === "click" ? await api().check_step(step) : null;
      err.textContent = problem || ""; err.hidden = !problem;
    };
    const valueRow = h("div", { class: "value-row" });
    if (step.type === "click") {
      const sel = h("select", { onchange: () => { step.value = sel.value; save(0); } }, ...STATIC.clicks.map(([k, l]) => { const o = h("option", { value: k }, l); if (k === step.value) o.selected = true; return o; }));
      valueRow.append(sel);
    } else {
      const placeholder = (STATIC.step_types.find((s) => s[0] === step.type) || ["", "", ""])[2];
      const field = h(step.type === "text" ? "textarea" : "input", { class: "text", placeholder, rows: 2, style: "flex:1" });
      field.value = step.value || "";
      field.addEventListener("input", () => { step.value = field.value; save(500); clearTimeout(field.t); field.t = setTimeout(check, 400); });
      valueRow.append(field);
      if (step.type === "keys") valueRow.append(btn("Aufnehmen", async () => { const c = await recordKeys(step.value || ""); if (c) { step.value = c; field.value = c; save(0); check(); } }, "small", "record"));
      if (step.type === "run") {
        valueRow.append(btn("", async () => { const p = await api().browse_file(); if (p) { step.value = p; field.value = p; save(0); check(); } }, "small", "folder", { title: "Datei wählen" }));
        const args = h("input", { class: "text", placeholder: "Argumente (optional)", style: "width:150px" });
        args.value = step.args || "";
        args.addEventListener("input", () => { step.args = args.value; save(500); });
        valueRow.append(args);
      }
    }
    const tools = h("div", { class: "row", style: "gap:2px" },
      btn("", () => { [cmd.steps[i - 1], cmd.steps[i]] = [cmd.steps[i], cmd.steps[i - 1]]; save(0); drawSteps(); }, "ghost small", "up", { disabled: i === 0, title: "Nach oben" }),
      btn("", () => { [cmd.steps[i + 1], cmd.steps[i]] = [cmd.steps[i], cmd.steps[i + 1]]; save(0); drawSteps(); }, "ghost small", "down", { disabled: i === cmd.steps.length - 1, title: "Nach unten" }),
      btn("", () => { cmd.steps.splice(i, 1); save(0); drawSteps(); }, "ghost small", "trash", { title: "Entfernen" }));
    check();
    return h("div", { class: "step-box" }, h("div", { class: "n" }, String(i + 1)), type, h("div", {}), tools, valueRow, err);
  }
  drawSteps();
  const usage = h("div", { class: "sub", style: "margin-top:16px" });
  const places = [];
  for (const [pid, p] of Object.entries(cfg.profiles)) for (const [g, label] of STATIC.gestures) if (p[g] === "cmd:" + id) places.push(`${p.label || pid} › ${label}`);
  for (const [key, title] of [["everywhere", "Überall"], ["mouse_mode", "Maus-Modus"]]) for (const [g, a] of Object.entries(cfg[key])) if (a === "cmd:" + id) places.push(`${title} › ${gestureLabel(g)}`);
  usage.textContent = places.length ? "Liegt auf: " + places.join(", ") : "Noch keiner Geste zugeordnet – unter „Belegung“ eine Geste wählen und den Befehl aus „Eigene Befehle“ nehmen.";
  const test = btn("Testen", async () => {
    await flushSave();
    for (let n = 3; n > 0; n--) { test.lastChild.textContent = `Startet in ${n} s – Zielfenster anklicken`; test.disabled = true; await new Promise((r) => setTimeout(r, 1000)); }
    test.lastChild.textContent = "Testen"; test.disabled = false;
    api().run_command(id);
  }, "", "play");
  editor.append(h("div", { class: "label" }, "Name"), name,
    h("div", { class: "label", style: "margin-top:22px" }, "Schritte"), h("div", { class: "faint", style: "font-size:12.5px;margin-top:4px" }, "Werden der Reihe nach ausgeführt."), steps,
    h("div", { style: "margin-top:10px" }, btn("Schritt hinzufügen", () => { cmd.steps.push({ type: "keys", value: "", args: "" }); save(0); drawSteps(); }, "ghost", "plus")),
    usage,
    h("div", { class: "row", style: "margin-top:18px" }, test, btn("Auf Geste legen", () => go("bindings"), "ghost", "bindings"), h("div", { class: "spacer" }),
      btn("Löschen", async () => {
        if (!(await confirmBox("Befehl löschen", `Befehl „${cmd.name || id}“ löschen? Gesten, die ihn nutzen, werden auf „Nichts“ gesetzt.`, "Löschen", true))) return;
        delete cfg.commands[id];
        for (const section of [cfg.everywhere, cfg.mouse_mode, ...Object.values(cfg.profiles)]) for (const k in section) if (section[k] === "cmd:" + id) section[k] = "none";
        cmdSelected = null; save(0); render(true);
      }, "danger", "trash")));
}
async function newCommand() {
  const name = await promptBox("Neuer Befehl", "Wie soll der Befehl heißen? (z. B. „Spotify öffnen“)", "", "Anlegen");
  if (!name) return;
  const id = newId(name, cfg.commands);
  cfg.commands[id] = { name: name.slice(0, 40), steps: [{ type: "run", value: "", args: "" }] };
  cmdSelected = id;
  save(0);
  render(true);
}

function settings(el) {
  const setting = (title, desc, control, extraClass = "") => h("div", { class: "setting " + extraClass }, h("div", { class: "t" }, title), control, desc ? h("div", { class: "d" }, desc) : null);
  const slider = (title, path, min, max, step, fmt) => {
    const val = h("div", { class: "val" });
    const get = () => cfg[path[0]][path[1]];
    val.textContent = fmt(get());
    const input = range(min, max, step, get(), (v) => { cfg[path[0]][path[1]] = v; val.textContent = fmt(v); save(350); });
    return h("div", { class: "setting slider" }, h("div", { class: "t" }, title), val, input);
  };
  const hand = seg([["auto", "Automatisch"], ["left", "Links"], ["right", "Rechts"]], cfg.hand, (v) => { cfg.hand = v; save(0); });
  const start = h("select", { onchange: () => { cfg.start_profile = start.value; save(0); } },
    ...Object.keys(cfg.profiles).map((pid) => { const o = h("option", { value: pid }, profileLabel(pid)); if (pid === cfg.start_profile) o.selected = true; return o; }));
  const usb = h("input", { class: "text", placeholder: "automatisch", style: "width:220px" });
  usb.value = cfg.usb || "";
  usb.addEventListener("change", () => { const v = usb.value.trim(); if (v) cfg.usb = v.startsWith("usb:") ? v : "usb:" + v; else delete cfg.usb; save(0); toast("Gespeichert – gilt nach einem Neustart von BandControl."); });
  const preview = h("img", { class: "photo-preview", src: S.band_photo || "band.png" });

  el.append(head("Einstellungen", "Mauszeiger, Drehregler, Darstellung, Start und Daten."), h("div", { class: "stack" },
    h("div", { class: "glass card" }, h("h3", {}, "Hand"), h("div", { class: "sub" }, "An welchem Handgelenk trägst du das Band? „Automatisch“ übernimmt die Einstellung vom Band."), h("div", { style: "margin-top:14px" }, hand)),
    h("div", { class: "glass card" }, h("h3", {}, "Mauszeiger"), h("div", { class: "sub" }, "Im Maus-Modus bewegt dein Unterarm den Zeiger."),
      slider("Tempo", ["cursor", "speed"], 15, 120, 1, (v) => Math.round(v)),
      slider("Ruhe (0 = direkt, 1 = sehr ruhig)", ["cursor", "steadiness"], 0, 1, 0.05, (v) => Number(v).toFixed(2)),
      slider("Beschleunigung schneller Bewegungen", ["cursor", "flick_boost"], 1, 3, 0.1, (v) => Number(v).toFixed(1) + "×"),
      slider("Scroll-Schritte pro Wisch", ["cursor", "scroll_notches"], 1, 10, 1, (v) => Math.round(v))),
    h("div", { class: "glass card" }, h("h3", {}, "Pinch + Drehen"), h("div", { class: "sub" }, "Zeigefinger halten und Handgelenk drehen. Was es tut, stellst du pro Profil unter „Belegung“ ein."),
      slider("Empfindlichkeit", ["dial", "sensitivity"], 0.5, 4, 0.1, (v) => Number(v).toFixed(1) + "×"),
      setting("Drehrichtung umkehren", null, toggle("", cfg.dial.invert, (on) => { cfg.dial.invert = on; save(0); }))),
    h("div", { class: "glass card" }, h("h3", {}, "Darstellung"),
      h("div", { class: "row", style: "margin-top:14px;gap:16px" }, preview, h("div", { style: "flex:1" },
        h("div", { style: "font-weight:550" }, S.band_photo ? "Eigenes Foto" : "3D-Modell des Neural Bands"),
        h("div", { class: "sub" }, "Du kannst ein eigenes Foto von deinem Band verwenden. Es bleibt nur auf diesem PC."),
        h("div", { class: "row", style: "margin-top:10px" }, btn("Eigenes Foto wählen …", async () => { const r = await api().choose_band_photo(); if (r && r.error) infoBox("Foto", r.error); else if (r) render(true); }, "", "image"),
          S.band_photo ? btn("Modell verwenden", async () => { await api().reset_band_photo(); render(true); }, "ghost") : null)))),
    h("div", { class: "glass card" }, h("h3", {}, "Start & Hinweise"),
      setting("Mit Windows starten", null, toggle("", S.autostart, (on) => api().set_autostart(on))),
      setting("Beim Start nur im Infobereich (Tray) zeigen", null, toggle("", cfg.start_minimized, (on) => { cfg.start_minimized = on; save(0); })),
      setting("Windows-Hinweise bei Profil- und Moduswechsel", null, toggle("", cfg.notifications, (on) => { cfg.notifications = on; save(0); })),
      setting("Startprofil", null, start)),
    h("div", { class: "glass card" }, h("h3", {}, "Bluetooth-Stick"), h("div", { class: "sub" }, "Normalerweise automatisch. Nimmt BandControl den falschen Stick, trag die USB-ID ein, z. B. 2357:0604 (TP-Link UB500)."),
      h("div", { style: "margin-top:14px" }, usb)),
    h("div", { class: "glass card" }, h("h3", {}, "Daten & Fehlersuche"), h("div", { class: "sub" }, "Einstellungen, Kopplung und Protokoll liegen in " + STATIC.data_dir + "."),
      h("div", { class: "row wrap", style: "margin-top:14px" }, btn("Protokoll öffnen", () => api().open_log(), "", "info"), btn("Datenordner öffnen", () => api().open_folder(), "", "folder"),
        h("div", { class: "spacer" }), btn("Zurücksetzen", async () => {
          if (!(await confirmBox("Einstellungen zurücksetzen", "Alle Belegungen, Profile und Zeiger-Einstellungen auf den Auslieferungszustand setzen? Eigene Befehle und die Kopplung bleiben erhalten.", "Zurücksetzen", true))) return;
          const r = await api().reset_settings(); cfg = r.config; cfgRev = r.rev; render(true); toast("Zurückgesetzt");
        }, "danger")))));
}

function updates(el) {
  const status = h("div", { class: "sub" });
  const check = btn("Nach Updates suchen", async () => {
    check.disabled = true; status.textContent = "Suche nach Updates …";
    const r = await api().check_update();
    check.disabled = false;
    status.textContent = r.error ? r.error : r.version ? `Version ${r.version} ist verfügbar.` : "Du hast die neueste Version.";
    status.style.color = r.error ? "var(--warn)" : r.version ? "var(--ok)" : "";
  }, "", "updates");
  const releaseCard = h("div", { class: "glass card" });
  const auto = toggle("Beim Start automatisch nach Updates suchen", cfg.updates.auto_check, (on) => { cfg.updates.auto_check = on; save(0); });
  el.append(head("Updates & Info", "BandControl aktuell halten."), h("div", { class: "stack" },
    h("div", { class: "glass card" }, h("div", { class: "row", style: "gap:18px" }, h("div", { class: "icon-bubble", style: "width:56px;height:56px;border-radius:18px" }, icon("band", 26)),
      h("div", { style: "flex:1" }, h("h3", { style: "font-size:19px" }, "BandControl"), h("div", { class: "muted" }, "Version " + STATIC.version), status), check)),
    releaseCard,
    h("div", { class: "glass card" }, h("h3", {}, "Update-Einstellungen"), h("div", { class: "sub" }, `Updates kommen als GitHub-Release aus ${STATIC.repo}. Die Installation läuft still im Hintergrund; Einstellungen, Befehle und die Kopplung bleiben erhalten.`),
      h("div", { style: "margin-top:14px" }, auto)),
    h("div", { class: "glass card" }, h("h3", {}, "Über BandControl"), h("div", { class: "sub" },
      "Steuert Windows mit dem Meta Neural Band. Inoffiziell – nicht von Meta unterstützt. Das Band-Protokoll stammt aus dem Open-Source-Projekt Kinesis (MIT-Lizenz), der Bluetooth-Stack ist Bumble von Google (Apache 2.0). Das 3D-Modell des Bandes ist eine eigene Darstellung, die Realtek-Firmware stammt aus linux-firmware."),
      h("div", { class: "row wrap", style: "margin-top:14px" }, btn("Projekt auf GitHub", () => api().open_url("https://github.com/" + STATIC.repo), "ghost", "link"),
        btn("Kinesis", () => api().open_url("https://github.com/callbacked/kinesis"), "ghost", "link"), btn("Bumble", () => api().open_url("https://github.com/google/bumble"), "ghost", "link")))));
  if (!STATIC.can_install) { status.textContent = "Diese Version läuft aus dem Quellcode – installieren geht nur in der installierten Version."; }
  live.updates = () => {
    const u = S.update;
    releaseCard.hidden = !u;
    if (!u) return;
    const busy = S.update_busy;
    fill(releaseCard, h("div", { class: "row" }, h("div", { class: "icon-bubble" }, icon("download")), h("div", { style: "flex:1" }, h("h3", {}, `Version ${u.version} ist verfügbar`),
      h("div", { class: "sub" }, busy ? S.update_status || "Wird geladen …" : S.update_error || "Ein Klick genügt – BandControl lädt das Update, prüft es und startet danach neu.")),
      btn("Jetzt aktualisieren", installUpdate, "primary", "download", { disabled: busy || !STATIC.can_install })),
      busy ? h("div", { class: "progress" }, h("div", { style: `width:${Math.round((S.update_progress || 0) * 100)}%` })) : null,
      u.notes ? h("div", { class: "notes" }, u.notes) : null,
      h("div", { style: "margin-top:12px" }, btn("Release auf GitHub ansehen", () => api().open_url(u.page), "ghost small", "link")));
  };
}

function onGesture(name) {
  if (page === "bindings" && live.bindings_rows && live.bindings_rows[name]) {
    const row = live.bindings_rows[name];
    row.classList.add("flash");
    setTimeout(() => row.classList.remove("flash"), 60);
  }
  if (page === "overview") {
    const icon = document.querySelector(".activity .glyph");
    if (icon) { icon.classList.remove("flash"); void icon.getBoundingClientRect(); icon.classList.add("flash"); }
  }
}

// -- start ------------------------------------------------------------------------------------
async function init() {
  STATIC = await api().get_static();
  $("version").textContent = "Version " + STATIC.version;
  applyState(await api().ready());
  buildNav();
  await go(S.setup.paired ? "overview" : "setup");
  document.addEventListener("contextmenu", (e) => { if (!e.target.closest("input, textarea")) e.preventDefault(); });
}
if (window.pywebview && window.pywebview.api) init(); else window.addEventListener("pywebviewready", init);

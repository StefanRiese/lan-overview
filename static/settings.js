// Settings & status: the page settings, the sites on the server (status, add, update, remove),
// the server's status (from /api/status) and the backup of the settings.
"use strict";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
};
const REFRESH = 30000;
const SECTIONS = ["sites", "network", "mine"];

function bytes(n) {
  if (n === null || n === undefined) return "–";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  return `${n >= 10 || i === 0 ? Math.round(n) : n.toFixed(1)} ${units[i]}`;
}
function duration(sec) {
  if (sec === null || sec === undefined) return "–";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d) return `${d} d ${h} h`;
  if (h) return `${h} h ${m} min`;
  return `${Math.max(m, 0)} min`;
}
function when(t) {
  if (!t) return "–";
  const d = new Date(t * 1000);
  const today = new Date().toDateString() === d.toDateString();
  return today ? `today ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`
    : d.toLocaleString([], { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}
function since(t, now) {
  const span = el("span", "", t ? duration(now - t) : "–");
  if (t) span.title = `since ${when(t)}`;
  return span;
}
function bar(used, total) {
  const wrap = el("span", "meter");
  const fill = el("span");
  const share = total ? used / total : 0;
  fill.style.width = `${Math.min(100, Math.round(share * 100))}%`;
  if (share > 0.9) wrap.classList.add("bad");
  wrap.append(fill);
  return wrap;
}
function fact(label, value, extra) {
  const box = el("div", "fact");
  box.append(el("span", "label", label), el("span", "value", value));
  if (extra) box.append(extra);
  return box;
}
function row(cells) {
  const tr = el("tr");
  for (const c of cells) {
    const td = el("td", c.cls);
    if (c.node) td.append(c.node); else td.textContent = c.text ?? "";
    tr.append(td);
  }
  return tr;
}
function pill(text, kind) { return el("span", `pill ${kind || ""}`, text); }

let toastTimer;
function say(text, bad) {
  const t = $("toast");
  t.textContent = text;
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ""; }, bad ? 6000 : 2500);
}

async function api(method, path, body) {
  const r = await fetch(path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
    cache: "no-store",
  });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `server answered ${r.status}`);
  return r.status === 204 ? null : r.json();
}

let data = null;    // /api/data: settings, sites as the overview shows them, uploads
let status = null;  // /api/status

// ---------------------------------------------------------------- tabs
const tabs = [...document.querySelectorAll(".tabs [role=tab]")];
function showTab() {
  const current = tabs.find((t) => t.hash === location.hash) || tabs[0];
  for (const t of tabs) {
    t.setAttribute("aria-selected", String(t === current));
    t.tabIndex = t === current ? 0 : -1;
    $(t.getAttribute("aria-controls")).hidden = t !== current;
  }
  current.scrollIntoView({ block: "nearest", inline: "nearest" });  // the tab row scrolls on phones
}
window.addEventListener("hashchange", showTab);  // back, forward, typed addresses
function openTab(tab) {
  // not by following the link: the browser would take the focus away from the tab
  if (tab.hash !== location.hash) history.pushState(null, "", tab.hash);
  showTab();
  tab.focus();
}
document.querySelector(".tabs").addEventListener("click", (e) => {
  const tab = e.target.closest("[role=tab]");
  if (!tab || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;  // e.g. open in a new browser tab
  e.preventDefault();
  openTab(tab);
});
document.querySelector(".tabs").addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.altKey || e.metaKey || e.shiftKey) return;
  const i = tabs.indexOf(e.target), last = tabs.length - 1;
  const to = { ArrowRight: i === last ? 0 : i + 1, ArrowLeft: i === 0 ? last : i - 1, Home: 0, End: last }[e.key];
  if (i < 0 || to === undefined) return;
  e.preventDefault();
  openTab(tabs[to]);
});
showTab();

// ---------------------------------------------------------------- page settings
const setForm = $("settings-form"), fs = setForm.elements;
for (const sec of SECTIONS) {
  const rowEl = el("div", "secrow");
  const name = el("label", "", sec === "sites" ? "Sites found on this server" : sec === "network" ? "Pages in the network" : "Links");
  const input = el("input");
  input.name = `name-${sec}`;
  input.maxLength = 60;
  name.append(input);
  const show = el("label", "check");
  const box = el("input");
  box.type = "checkbox";
  box.name = `show-${sec}`;
  show.append(box, " Show");
  rowEl.append(name, show);
  $("section-settings").append(rowEl);
}

function applyTheme(theme) {
  const root = document.documentElement;
  if (theme === "light" || theme === "dark") root.dataset.theme = theme;
  else delete root.dataset.theme;
  try { localStorage.setItem("lan-overview-theme", theme || "auto"); } catch { /* private mode */ }
}

function fillSettings() {
  const s = data.settings;
  fs.title.value = s.title;
  fs.subtitle.value = s.subtitle;
  fs.theme.value = s.theme || "auto";
  for (const sec of SECTIONS) {
    fs[`name-${sec}`].value = s.sections[sec].name;
    fs[`show-${sec}`].checked = !s.sections[sec].hidden;
  }
  applyTheme(s.theme);
}

setForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const settings = { title: fs.title.value.trim(), subtitle: fs.subtitle.value.trim(), theme: fs.theme.value, sections: {} };
  for (const sec of SECTIONS)
    settings.sections[sec] = { name: fs[`name-${sec}`].value.trim(), hidden: !fs[`show-${sec}`].checked };
  try {
    await api("PUT", "/api/settings", settings);
    data = await api("GET", "/api/data");
    fillSettings();
    say("Settings saved for every device.");
  } catch (err) {
    say(`Could not save the settings: ${err.message}`, true);
  }
});
for (const r of setForm.querySelectorAll("input[name=theme]")) r.addEventListener("change", () => applyTheme(fs.theme.value));

// ---------------------------------------------------------------- sites on this server
function actionButton(label, text, fn, cls) {
  const b = el("button", `small ${cls || ""}`, text);
  b.type = "button";
  b.title = label;
  b.setAttribute("aria-label", label);
  b.addEventListener("click", fn);
  return b;
}

async function check(path, out) {
  const t0 = performance.now();
  try {
    const r = await fetch(path, { method: "HEAD", cache: "no-store", redirect: "follow" });
    const ms = Math.round(performance.now() - t0);
    out.textContent = r.ok ? `OK · ${ms} ms` : `error ${r.status}`;
    out.className = `pill ${r.ok ? "ok" : "bad"}`;
  } catch {
    out.textContent = "no answer";
    out.className = "pill bad";
  }
}

function pageRow(site) {
  const path = site ? `/${site.name}/` : "/";
  const answer = el("span", "pill", "checking…");
  const link = el("a", "", path);
  link.href = path;
  link.target = "_blank";
  link.rel = "noopener";
  const name = el("span", "", site ? site.title : "Overview");
  const note = !site ? "start page" : !site.index ? "no index.html" : site.hidden ? "hidden on the overview" : "";
  if (note) name.append(" ", el("em", "tag", note));
  check(path, answer);
  const actions = el("span", "row nowrap");
  if (site && data.uploads === "on") {
    actions.append(actionButton(`New version of /${site.name}/`, "⇪ Update", () => openUpload("update", site.name)),
      actionButton(`Remove /${site.name}/`, "×", () => openUpload("remove", site.name), "danger"));
  }
  return row([{ node: name }, { node: link }, { node: answer },
    { text: site ? bytes(site.size) : "", cls: "num" }, { text: site ? `${site.files}${site.more ? "+" : ""}` : "", cls: "num" },
    { text: site ? when(site.changed) : "" }, { node: actions, cls: "actions" }]);
}

function renderSites() {
  $("pages").tBodies[0].replaceChildren(pageRow(null), ...status.sites.map(pageRow));
  $("add-site").hidden = data.uploads !== "on";
  $("uploads-note").textContent = {
    on: "Add a site, or replace one with a new version, by uploading a zip of the built site. Needs the upload password.",
    off: "Adding and updating sites from this page is off. To turn it on, run on the server, as root: lan-overview set-upload-password",
    "no-access": "Uploads are on, but the service may not write the site folder. Run on the server, as root: lan-overview set-upload-password",
  }[data.uploads] || "";
}

// ---------------------------------------------------------------- server, services, ports
function renderServer(s, now) {
  const facts = [fact("Host", s.host), fact("System", s.os || "–"), fact("Up for", duration(s.uptime))];
  if (s.load) facts.push(fact("Load (1/5/15 min)", s.load.map((x) => x.toFixed(2)).join(" · ") + (s.cpus ? ` on ${s.cpus} CPU${s.cpus > 1 ? "s" : ""}` : "")));
  if (s.memory) {
    const used = s.memory.total - s.memory.available;
    facts.push(fact("Memory", `${bytes(used)} of ${bytes(s.memory.total)}`, bar(used, s.memory.total)));
  }
  for (const d of s.disks)
    facts.push(fact(`Disk ${d.path}`, `${bytes(d.used)} of ${bytes(d.total)}`, bar(d.used, d.total)));
  facts.push(fact("lan-overview", s.version));
  $("facts").replaceChildren(...facts);
  $("subtitle").textContent = `${s.host} · as of ${new Date(now * 1000).toLocaleTimeString()}`;
  document.title = `Settings & status · ${s.host}`;
  $("footer").textContent = `lan-overview ${s.version} on ${s.host}. The status updates every ${REFRESH / 1000} s; the page checks run on load and with Refresh.`;
}

function renderServices(list, now) {
  $("services-table").hidden = !list.length;
  $("no-services").hidden = list.length > 0;
  $("services-table").tBodies[0].replaceChildren(...list.map((s) => row([
    { node: pill(s.name, "ok") }, { text: s.desc }, { node: since(s.since, now), cls: "nowrap" },
    { text: bytes(s.memory), cls: "num" }, { text: s.processes, cls: "num" },
  ])));
}

function renderPorts(list) {
  $("ports-table").hidden = !list.length;
  $("no-ports").hidden = list.length > 0;
  const where = (p) => p.open === "all" ? pill("the network", "warn")
    : p.open === "local" ? pill("this server only", "ok") : pill(p.addresses.join(", "), "warn");
  $("ports-table").tBodies[0].replaceChildren(...list.map((p) => row([
    { text: p.port, cls: "num" }, { text: p.name || "–" }, { node: where(p) },
  ])));
}

// ---------------------------------------------------------------- loading
let timer;
async function load(full) {
  clearTimeout(timer);
  try {
    const [d, st] = await Promise.all([full || !data ? api("GET", "/api/data") : data, api("GET", "/api/status")]);
    const first = !data;
    data = d;
    status = st;
    if (first) fillSettings();
    if (full) renderSites();
    renderServer(st.server, st.time);
    renderServices(st.services, st.time);
    renderPorts(st.ports);
  } catch (err) {
    say(`Could not load: ${err.message}`, true);
  }
  timer = setTimeout(() => load(false), REFRESH);
}
$("refresh").addEventListener("click", () => load(true));

// ---------------------------------------------------------------- uploads: add, update, remove a site
const upDlg = $("upload"), upForm = $("upload-form"), fu = upForm.elements;
const PW_KEY = "lan-overview-upload-password";  // for this browser tab only
let upMode = null, upName = "", uploading = null;

function openUpload(mode, name) {
  upMode = mode;
  upName = name || "";
  upForm.reset();
  upForm.className = mode;
  $("upload-h").textContent = mode === "remove" ? `Remove /${name}/` : mode === "update" ? `New version of /${name}/` : "Add site";
  $("upload-go").textContent = mode === "remove" ? "Remove" : "Upload";
  $("upload-go").classList.toggle("danger", mode === "remove");
  fu.name.required = mode === "add";
  fu.file.required = mode !== "remove";
  fu.password.required = true;
  try { fu.password.value = sessionStorage.getItem(PW_KEY) || ""; } catch { /* private mode */ }
  $("upload-status").textContent = mode === "remove" ? "The site's files are deleted on the server. This cannot be undone." : "";
  $("upload-progress").hidden = true;
  upDlg.showModal();
  (mode === "add" ? fu.name : mode === "update" ? fu.file : fu.password).focus();
}
$("add-site").addEventListener("click", () => openUpload("add"));
fu.name.addEventListener("input", () => {
  fu.name.value = fu.name.value.toLowerCase().replace(/[^a-z0-9-]/g, "-");
  const exists = status && status.sites.some((x) => x.name === fu.name.value);
  $("upload-status").textContent = exists ? `/${fu.name.value}/ exists: it will be replaced.` : "";
});

function sendZip(name, file, password) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    uploading = xhr;
    xhr.open("PUT", `/api/sites/${name}/files`);
    xhr.setRequestHeader("Content-Type", "application/zip");
    xhr.setRequestHeader("X-Upload-Password", password);
    const progress = $("upload-progress");
    progress.hidden = false;
    progress.value = 0;
    xhr.upload.onprogress = (e) => {
      if (!e.lengthComputable) return;
      progress.value = e.loaded / e.total;
      $("upload-status").textContent = e.loaded < e.total
        ? `Uploading… ${Math.round((e.loaded / e.total) * 100)} %` : "Unpacking on the server…";
    };
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText || "{}"); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else reject(Object.assign(new Error(body.error || `server answered ${xhr.status}`), { status: xhr.status }));
    };
    xhr.onerror = () => reject(new Error("the connection broke off"));
    xhr.onabort = () => reject(new Error("cancelled"));
    xhr.send(file);
  });
}

upForm.addEventListener("submit", async (e) => {
  if (e.submitter && e.submitter.value === "cancel") { if (uploading) uploading.abort(); return; }
  e.preventDefault();
  const name = upMode === "add" ? fu.name.value.trim() : upName;
  const password = fu.password.value;
  const file = fu.file.files[0];
  if (upMode === "add" && !/^[a-z0-9][a-z0-9-]*$/.test(name)) { fu.name.reportValidity(); return; }
  if (upMode !== "remove" && file && !/\.zip$/i.test(file.name) && file.type !== "application/zip") {
    $("upload-status").textContent = "Choose a .zip file.";
    return;
  }
  const go = $("upload-go");
  go.disabled = true;
  try {
    let msg;
    if (upMode === "remove") {
      const r = await fetch(`/api/sites/${name}`, { method: "DELETE", headers: { "X-Upload-Password": password } });
      if (!r.ok) throw Object.assign(new Error((await r.json().catch(() => ({}))).error || `server answered ${r.status}`), { status: r.status });
      msg = `/${name}/ removed from the server.`;
    } else {
      const res = await sendZip(name, file, password);
      msg = `/${name}/ ${res.replaced ? "updated" : "added"}: ${res.files} files.`;
    }
    try { sessionStorage.setItem(PW_KEY, password); } catch { /* private mode */ }
    upDlg.close();
    await load(true);
    say(msg);
  } catch (err) {
    if (err.status === 401) {
      try { sessionStorage.removeItem(PW_KEY); } catch { /* private mode */ }
      fu.password.value = "";
      fu.password.focus();
    }
    $("upload-status").textContent = err.message === "cancelled" ? "Cancelled." : `Did not work: ${err.message}`;
    $("upload-progress").hidden = true;
  } finally {
    go.disabled = false;
    uploading = null;
  }
});
upDlg.addEventListener("close", () => { if (uploading) uploading.abort(); });

// ---------------------------------------------------------------- backup
$("load-config").addEventListener("click", () => $("config-file").click());
$("config-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  let doc;
  try { doc = JSON.parse(await file.text()); } catch { say("That file is not a settings file (JSON).", true); return; }
  if (!confirm(`Replace all settings, sites and links by "${file.name}"? This changes the overview for everyone.`)) return;
  try {
    await api("PUT", "/api/config", doc);
    data = await api("GET", "/api/data");
    fillSettings();
    renderSites();
    say("Settings loaded. Icons are fetched again in the background.");
  } catch (err) {
    say(`Could not load the settings: ${err.message}`, true);
  }
});

load(true);

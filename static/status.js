// Server status page: renders /api/status and checks from the browser that every page answers.
"use strict";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
};
const REFRESH = 30000;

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

// ---------------------------------------------------------------- parts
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
  $("server").replaceChildren(...facts);
  $("subtitle").textContent = `${s.host} · as of ${new Date(now * 1000).toLocaleTimeString()}`;
  document.title = `Server status · ${s.host}`;
}

function pageRow(title, path, note, size, files, changed) {
  const answer = el("span", "pill", "checking…");
  const link = el("a", "", path);
  link.href = path;
  link.target = "_blank";
  link.rel = "noopener";
  const name = el("span", "", title);
  if (note) name.append(" ", el("em", "tag", note));
  check(path, answer);
  return row([{ node: name }, { node: link }, { node: answer }, { text: size, cls: "num" }, { text: files, cls: "num" }, { text: changed }]);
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

function renderPages(sites) {
  const rows = [pageRow("Overview", "/", "start page", "", "", "")];
  for (const s of sites) {
    const note = !s.index ? "no index.html" : s.hidden ? "hidden on the overview" : "";
    rows.push(pageRow(s.title, `/${s.name}/`, note, bytes(s.size), `${s.files}${s.more ? "+" : ""}`, when(s.changed)));
  }
  $("pages").tBodies[0].replaceChildren(...rows);
}

function renderServices(list, now) {
  $("services").hidden = !list.length;
  $("no-services").hidden = list.length > 0;
  $("services").tBodies[0].replaceChildren(...list.map((s) => row([
    { node: pill(s.name, "ok") }, { text: s.desc }, { node: since(s.since, now), cls: "nowrap" },
    { text: bytes(s.memory), cls: "num" }, { text: s.processes, cls: "num" },
  ])));
}

function renderPorts(list) {
  $("ports").hidden = !list.length;
  $("no-ports").hidden = list.length > 0;
  const where = (p) => p.open === "all" ? pill("the network", "warn")
    : p.open === "local" ? pill("this server only", "ok") : pill(p.addresses.join(", "), "warn");
  $("ports").tBodies[0].replaceChildren(...list.map((p) => row([
    { text: p.port, cls: "num" }, { text: p.name || "–" }, { node: where(p) },
  ])));
}

// ---------------------------------------------------------------- loading
let timer;
async function load(withPages) {
  clearTimeout(timer);
  try {
    const r = await fetch("/api/status", { cache: "no-store" });
    if (!r.ok) throw new Error(`server answered ${r.status}`);
    const d = await r.json();
    renderServer(d.server, d.time);
    if (withPages) renderPages(d.sites);
    renderServices(d.services, d.time);
    renderPorts(d.ports);
    $("footer").textContent = `Updates every ${REFRESH / 1000} s; the page checks run on load and with Refresh.`;
  } catch (err) {
    say(`Could not load the status: ${err.message}`, true);
  }
  timer = setTimeout(() => load(false), REFRESH);
}
$("refresh").addEventListener("click", () => load(true));
load(true);

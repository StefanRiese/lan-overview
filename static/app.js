// LAN overview: renders /api/data, and edits it in place (gear → settings, edit mode for the cards).
"use strict";

const SECTIONS = ["sites", "network", "mine"];
const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
};

let data = null;      // the last /api/data answer
let editing = false;  // edit mode for the cards
let dragged = null;

// ---------------------------------------------------------------- server
async function api(method, path, body) {
  const r = await fetch(path, {
    method,
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || `server answered ${r.status}`);
  return r.status === 204 ? null : r.json();
}

let toastTimer;
function say(text, bad) {
  const t = $("toast");
  t.textContent = text;
  t.className = "show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ""; }, bad ? 6000 : 2500);
}

// ---------------------------------------------------------------- icons
// [name, label, keywords (a word in the title or address that starts with one), SVG]
const SYMBOLS = [
  ["printer", "Printer", "drucker printer print octoprint prusa bambu mainsail fluidd klipper scanner 3d", '<path d="M7 9V3h10v6"/><rect x="3" y="9" width="18" height="8" rx="2"/><path d="M7 14h10v7H7z"/>'],
  ["router", "Router / network", "router wlan wifi unifi fritz netzwerk network switch mesh repeater access", '<rect x="3" y="14" width="18" height="6" rx="1.5"/><path d="M7 17h.01M11 17h.01M12 14v-2"/><path d="M8.5 9.5a5 5 0 0 1 7 0M6 7a8.5 8.5 0 0 1 12 0"/>'],
  ["nas", "NAS / storage", "nas synology diskstation qnap truenas storage speicher backup dateien files disk", '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M4 9h16M4 15h16M8 6h.01M8 12h.01M8 18h.01"/>'],
  ["server", "Server", "server proxmox docker portainer host vm kubernetes unraid", '<rect x="3" y="4" width="18" height="7" rx="1.5"/><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6"/>'],
  ["camera", "Camera", "kamera camera cam frigate eufy überwachung klingel doorbell reolink blink", '<path d="M3 8h4l2-3h6l2 3h4v11H3z"/><circle cx="12" cy="13" r="3.5"/>'],
  ["tv", "TV / video", "tv fernseher video plex jellyfin emby kodi film movie netflix youtube mediathek", '<rect x="3" y="5" width="18" height="12" rx="2"/><path d="M8 21h8M12 17v4"/>'],
  ["music", "Music", "musik music sonos spotify radio audio podcast lautsprecher speaker navidrome", '<path d="M9 18V5l11-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="17" cy="16" r="3"/>'],
  ["light", "Light", "licht light lampe lamp hue wled led beleuchtung", '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3z"/>'],
  ["home", "Smart home", "home haus smarthome hausautomation iobroker openhab homey homematic homebridge zigbee", '<path d="M3 11l9-8 9 8"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>'],
  ["heating", "Heating", "heizung heating thermostat klima temperatur temperature wärmepumpe", '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/>'],
  ["weather", "Weather", "wetter weather regen forecast", '<circle cx="8" cy="8" r="3"/><path d="M8 2v1M2 8h1M3.8 3.8l.7.7M12.2 3.8l-.7.7"/><path d="M10 20h7a3.5 3.5 0 0 0 0-7 5 5 0 0 0-9.6 1.6A2.8 2.8 0 0 0 10 20z"/>'],
  ["energy", "Energy", "solar energie energy strom power batterie wallbox wechselrichter inverter zähler", '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>'],
  ["calendar", "Calendar", "kalender calendar termine stundenplan planer", '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>'],
  ["mail", "Mail", "mail email webmail post gmail outlook", '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>'],
  ["cloud", "Cloud", "cloud nextcloud owncloud drive dropbox onedrive seafile", '<path d="M7 19h10a4.5 4.5 0 0 0 .5-9 6 6 0 0 0-11.5 2A3.5 3.5 0 0 0 7 19z"/>'],
  ["photo", "Photos", "foto photo bilder immich pictures galerie gallery photoprism", '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M21 16l-5-5-9 9"/>'],
  ["code", "Code", "git gitlab github gitea forgejo code jenkins entwicklung", '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M14 4l-4 16"/>'],
  ["book", "Docs / school", "wiki docs doku dokumentation handbuch notes notizen bookstack paperless buch book schule school bibliothek", '<path d="M4 4h6a3 3 0 0 1 2 1 3 3 0 0 1 2-1h6v15h-6a2 2 0 0 0-2 2 2 2 0 0 0-2-2H4z"/><path d="M12 5v16"/>'],
  ["chart", "Monitoring", "grafana monitoring statistik stats dashboard influx uptime prometheus netdata", '<path d="M3 3v18h18"/><path d="M7 15l4-4 3 3 6-7"/>'],
  ["shield", "Security / VPN", "vpn wireguard pihole adguard firewall sicherheit security passwort password vault bitwarden vaultwarden", '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>'],
  ["cart", "Shopping", "shop einkauf einkaufsliste shopping amazon grocy bestellung", '<circle cx="9" cy="20" r="1.5"/><circle cx="18" cy="20" r="1.5"/><path d="M2 3h3l2.5 12h12l2-8H6.5"/>'],
  ["food", "Recipes", "rezept rezepte recipe kochen cooking mealie essen food tandoor", '<path d="M7 3v8a2 2 0 0 0 4 0V3M9 3v18M17 3c-2 0-3 2-3 6s1 5 3 5v7"/>'],
  ["car", "Car", "auto car fahrzeug tesla laden", '<path d="M5 16v-5l2-5h10l2 5v5"/><path d="M3 16h18v3H3zM5 11h14"/>'],
  ["game", "Games", "spiel spiele game games minecraft steam", '<rect x="2" y="7" width="20" height="11" rx="4"/><path d="M7 10.5v4M5 12.5h4M15 12h.01M18 13.5h.01"/>'],
  ["tool", "Tools / generator", "generator tool tools werkzeug rechner calculator konfigurator", '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 0 0 5.4-5.4l-2.5 2.5-2.4-.6-.6-2.4z"/>'],
  ["web", "Web page", "web website webseite seite portal www", '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>'],
];

function guessSymbol(title, url) {
  for (const text of [title, (url || "").replace(/^[a-z]+:\/\//i, "")]) {
    const words = text.toLowerCase().split(/[^a-z0-9äöüß]+/).filter(Boolean);
    for (const [name, , keys] of SYMBOLS)
      if (keys.split(" ").some((k) => words.some((w) => (k.length < 4 ? w === k : w.startsWith(k))))) return name;
  }
  return null;
}
function symbolEl(name) {
  const sym = SYMBOLS.find((x) => x[0] === name);
  const span = el("span", "noicon sym");
  span.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${sym[3]}</svg>`;
  return span;
}
const letterEl = (title) => el("span", "noicon", ((title || "").trim()[0] || "?").toUpperCase());
const autoSymbol = (title, url) => { const g = guessSymbol(title, url); return g ? symbolEl(g) : letterEl(title); };
function imgEl(src, fallback) {
  const img = el("img");
  img.src = src;
  img.alt = "";
  img.addEventListener("error", () => img.replaceWith(fallback()));
  return img;
}

// item: a site ({choice, own.icon}) or a link ({icon, favicon})
function iconFor(item, kind) {
  const choice = (kind === "site" ? item.choice : item.icon) || "auto";
  const url = kind === "site" ? "" : item.url;
  if (choice.startsWith("sym:") && SYMBOLS.some((x) => x[0] === choice.slice(4))) return symbolEl(choice.slice(4));
  if (choice === "letter") return letterEl(item.title);
  const fallback = () => autoSymbol(item.title, url);
  if (kind === "site" && item.own && item.own.icon) return imgEl(item.own.icon, fallback);
  if (kind === "link" && item.favicon) return imgEl(`/api/icon/${item.id}?v=${item.iconv || 0}`, fallback);
  return fallback();
}

// ---------------------------------------------------------------- rendering
function card(item, kind, section) {
  const a = el("a", "card");
  a.dataset.key = kind === "site" ? item.name : item.id;
  a.href = kind === "site" ? `/${item.name}/` : item.url;
  a.target = "_blank";
  a.rel = "noopener";
  if (kind === "site" && item.hidden) a.classList.add("off");
  const text = el("div");
  text.append(el("h3", "", item.title));
  if (item.desc) text.append(el("p", "", item.desc));
  text.append(el("small", "", kind === "site"
    ? `/${item.name}/ · built ${item.built}${item.hidden ? " · hidden" : ""}`
    : item.url.replace(/^[a-z]+:\/\//, "")));
  a.append(iconFor(item, kind), text);

  const tools = el("span", "tools");
  const btn = (label, txt, fn) => {
    const b = el("button", "", txt);
    b.type = "button";
    b.title = label;
    b.setAttribute("aria-label", `${label} ${item.title}`);
    b.addEventListener("click", (e) => { e.preventDefault(); e.stopPropagation(); fn(b); });
    return b;
  };
  tools.append(btn("Edit", "✎", () => openItem(kind, item, section)));
  if (kind === "link") tools.append(btn("Remove", "×", () => removeLink(item)));
  const mv = el("span", "mv");
  mv.append(btn("Move earlier", "‹", (b) => move(a, -1, section, b)), btn("Move later", "›", (b) => move(a, 1, section, b)));
  a.append(tools, mv);
  return a;
}

function sorted(items, keyOf, keys) {
  const pos = (x) => { const i = keys.indexOf(keyOf(x)); return i < 0 ? keys.length : i; };
  return items.map((x, i) => [x, i]).sort((p, q) => pos(p[0]) - pos(q[0]) || p[1] - q[1]).map((p) => p[0]);
}

function render() {
  const s = data.settings;
  document.title = s.title;
  applyTheme(s.theme);
  $("title").textContent = s.title;
  $("subtitle").textContent = s.subtitle;
  for (const sec of SECTIONS) {
    const conf = s.sections[sec];
    const box = $(sec), section = box.closest("section");
    section.querySelector(".name").textContent = conf.name;
    section.querySelector(".tag").hidden = !conf.hidden;
    section.hidden = conf.hidden && !editing;
    section.classList.toggle("off", conf.hidden);
    const keys = data.order[sec] || [];
    let cards;
    if (sec === "sites") {
      const sites = data.sites.filter((x) => editing || !x.hidden);
      cards = sorted(sites, (x) => x.name, keys).map((x) => card(x, "site", sec));
    } else {
      const links = data.links.filter((x) => x.section === sec);
      cards = sorted(links, (x) => x.id, keys).map((x) => card(x, "link", sec));
    }
    box.replaceChildren(...cards);
    section.querySelector(".empty").hidden = cards.length > 0;
  }
  const status = el("a", "", "Server status");
  status.href = "/_overview/status.html";
  $("footer").replaceChildren(`${data.host} · lan-overview ${data.version} · `, status);
  for (const c of document.querySelectorAll("a.card")) c.draggable = editing;
  updateArrows();
}

// "auto": no attribute, the CSS follows the device; remembered for the next visit (index.html)
function applyTheme(theme) {
  const root = document.documentElement;
  if (theme === "light" || theme === "dark") root.dataset.theme = theme;
  else delete root.dataset.theme;
  try { localStorage.setItem("lan-overview-theme", theme || "auto"); } catch { /* private mode */ }
}

async function reload() {
  try {
    data = await api("GET", "/api/data");
    render();
  } catch (err) {
    say(`Could not load the page data: ${err.message}`, true);
  }
}

// ---------------------------------------------------------------- edit mode
function setEditing(on) {
  editing = on;
  document.body.classList.toggle("editing", on);
  $("editbar").hidden = !on;
  render();
}
$("done").addEventListener("click", () => setEditing(false));
// while editing, a click must not open the page
document.addEventListener("click", (e) => {
  if (editing && e.target.closest("a.card") && !e.target.closest("button")) e.preventDefault();
}, true);

async function saveOrder(section) {
  const keys = [...$(section).children].map((c) => c.dataset.key);
  data.order[section] = keys;
  try {
    await api("PUT", "/api/order", { section, keys });
    say("Order saved for every device.");
  } catch (err) {
    say(`Could not save the order: ${err.message}`, true);
  }
}
function updateArrows() {
  for (const sec of SECTIONS) {
    const cards = [...$(sec).children];
    cards.forEach((c, i) => {
      const [l, r] = c.querySelectorAll(".mv button");
      l.disabled = i === 0;
      r.disabled = i === cards.length - 1;
    });
  }
}
function move(c, step, section, button) {
  const sib = step < 0 ? c.previousElementSibling : c.nextElementSibling;
  if (!sib) return;
  if (step < 0) sib.before(c); else sib.after(c);
  updateArrows();
  saveOrder(section);
  button.focus();
}
// drag and drop with the mouse; touch devices use the arrows
for (const sec of SECTIONS) {
  const box = $(sec);
  box.addEventListener("dragstart", (e) => {
    const c = e.target.closest && e.target.closest("a.card");
    if (!editing || !c) { e.preventDefault(); return; }
    dragged = c;
    c.classList.add("dragging");
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", c.dataset.key);
  });
  box.addEventListener("dragover", (e) => {
    if (!dragged || dragged.parentElement !== box) return;
    e.preventDefault();
    const over = e.target.closest("a.card");
    if (!over || over === dragged) return;
    const r = over.getBoundingClientRect();
    const after = (e.clientY - r.top) / r.height + (e.clientX - r.left) / r.width > 1;
    if (after) over.after(dragged); else over.before(dragged);
  });
  box.addEventListener("drop", (e) => e.preventDefault());
  box.addEventListener("dragend", () => {
    if (!dragged) return;
    dragged.classList.remove("dragging");
    dragged = null;
    updateArrows();
    saveOrder(sec);
  });
}

async function removeLink(item) {
  if (!confirm(`Remove "${item.title}" for everyone?`)) return;
  try {
    await api("DELETE", `/api/links/${item.id}`);
    await reload();
    say("Removed.");
  } catch (err) {
    say(`Could not remove: ${err.message}`, true);
  }
}

// ---------------------------------------------------------------- card dialog
const itemDlg = $("item"), itemForm = $("item-form"), fi = itemForm.elements;
let current = null;  // {kind, item, section}

for (const sec of ["network", "mine"]) fi.section.append(new Option(data_name(sec), sec));
function data_name(sec) { return data ? data.settings.sections[sec].name : sec; }
fi.icon.append(new Option("Automatic", "auto"), new Option("First letter", "letter"));
for (const [name, label] of SYMBOLS) fi.icon.append(new Option(label, "sym:" + name));

function openItem(kind, item, section) {
  current = { kind, item, section };
  itemForm.reset();
  itemForm.className = kind === "site" ? "site" : "link";
  for (const opt of fi.section.options) opt.textContent = data_name(opt.value);
  if (kind === "site") {
    $("item-h").textContent = `Site /${item.name}/`;
    const o = item;  // shown values = override or own
    fi.title.value = o.title !== o.own.title ? o.title : "";
    fi.title.placeholder = o.own.title;
    fi.desc.value = o.desc !== o.own.desc ? o.desc : "";
    fi.desc.placeholder = o.own.desc || "";
    fi.icon.value = o.choice || "auto";
    fi.hidden.checked = !!o.hidden;
    $("icon-note").textContent = "Automatic: the site's own icon, else a symbol matching the name.";
  } else {
    $("item-h").textContent = item ? "Edit link" : "Add link";
    fi.title.placeholder = "Printer";
    fi.desc.placeholder = "";
    fi.title.required = fi.url.required = true;
    if (item) {
      fi.title.value = item.title;
      fi.url.value = item.url;
      fi.desc.value = item.desc || "";
      fi.icon.value = item.icon || "auto";
    }
    fi.section.value = item ? item.section : section;
    $("icon-note").textContent = "Automatic: the page's own icon (fetched when saving), else a symbol matching the name.";
  }
  fi.title.required = kind !== "site";
  fi.url.required = kind !== "site";
  $("item-save").textContent = kind === "link" && !item ? "Add" : "Save";
  previewIcon();
  itemDlg.showModal();
}

function previewIcon() {
  if (!current) return;
  const { kind, item } = current;
  let preview;
  if (kind === "site") {
    preview = iconFor({ ...item, title: fi.title.value || item.own.title, choice: fi.icon.value }, "site");
  } else {
    const it = { ...(item || {}), title: fi.title.value || "?", url: fi.url.value || "", icon: fi.icon.value };
    if (!item || item.url !== fi.url.value) it.favicon = "";
    preview = iconFor(it, "link");
  }
  $("iconprev").replaceChildren(preview);
}
for (const n of ["title", "url", "icon"]) fi[n].addEventListener("input", previewIcon);
fi.url.addEventListener("input", () => fi.url.setCustomValidity(""));

itemForm.addEventListener("submit", async (e) => {
  if (e.submitter && e.submitter.value === "cancel") return;  // the dialog closes by itself
  e.preventDefault();
  const { kind, item } = current;
  const save = $("item-save");
  try {
    save.disabled = true;
    if (kind === "site") {
      await api("PUT", `/api/sites/${item.name}`, {
        title: fi.title.value.trim(), desc: fi.desc.value.trim(), icon: fi.icon.value, hidden: fi.hidden.checked,
      });
    } else {
      let url = fi.url.value.trim();
      if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(url)) url = "http://" + url;
      let ok = false;
      try { ok = ["http:", "https:"].includes(new URL(url).protocol); } catch { /* not an address */ }
      if (!ok) { fi.url.setCustomValidity("An http or https address"); fi.url.reportValidity(); return; }
      const link = { section: fi.section.value, title: fi.title.value.trim(), url, desc: fi.desc.value.trim(), icon: fi.icon.value };
      if (!item) say("Adding… (looking for the page's icon)");
      if (item) await api("PUT", `/api/links/${item.id}`, link);
      else await api("POST", "/api/links", link);
    }
    itemDlg.close();
    await reload();
    say("Saved for every device.");
  } catch (err) {
    say(`Could not save: ${err.message}`, true);
  } finally {
    save.disabled = false;
  }
});
for (const b of document.querySelectorAll("[data-add]"))
  b.addEventListener("click", () => openItem("link", null, b.dataset.add));

// ---------------------------------------------------------------- settings dialog
const setDlg = $("settings"), setForm = $("settings-form"), fs = setForm.elements;
for (const sec of SECTIONS) {
  const row = el("div", "secrow");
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
  row.append(name, show);
  $("section-settings").append(row);
}

$("gear").addEventListener("click", () => {
  const s = data.settings;
  fs.title.value = s.title;
  fs.subtitle.value = s.subtitle;
  fs.theme.value = s.theme || "auto";
  for (const sec of SECTIONS) {
    fs[`name-${sec}`].value = s.sections[sec].name;
    fs[`show-${sec}`].checked = !s.sections[sec].hidden;
  }
  $("about").textContent = `lan-overview ${data.version} on ${data.host}`;
  setDlg.showModal();
});

setForm.addEventListener("submit", async (e) => {
  if (!e.submitter || e.submitter.value !== "save") return;
  e.preventDefault();
  const settings = { title: fs.title.value.trim(), subtitle: fs.subtitle.value.trim(), theme: fs.theme.value, sections: {} };
  for (const sec of SECTIONS)
    settings.sections[sec] = { name: fs[`name-${sec}`].value.trim(), hidden: !fs[`show-${sec}`].checked };
  try {
    await api("PUT", "/api/settings", settings);
    setDlg.close();
    await reload();
    say("Settings saved for every device.");
  } catch (err) {
    say(`Could not save the settings: ${err.message}`, true);
  }
});

$("edit-cards").addEventListener("click", () => { setDlg.close(); setEditing(true); });

$("load-config").addEventListener("click", () => $("config-file").click());
$("config-file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  let doc;
  try { doc = JSON.parse(await file.text()); } catch { say("That file is not a settings file (JSON).", true); return; }
  if (!confirm(`Replace all settings, sites and links by "${file.name}"? This changes the page for everyone.`)) return;
  try {
    await api("PUT", "/api/config", doc);
    setDlg.close();
    await reload();
    say("Settings loaded. Icons are fetched again in the background.");
  } catch (err) {
    say(`Could not load the settings: ${err.message}`, true);
  }
});

reload();

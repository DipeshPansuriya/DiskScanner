"use strict";
const token = location.hash.slice(1) || sessionStorage.getItem("token") || "";
sessionStorage.setItem("token", token);
history.replaceState(null, "", "/");

const $ = (s) => document.querySelector(s);

async function api(path, body) {
  const init = { headers: { "X-Token": token } };
  if (body !== undefined) Object.assign(init, { method: "POST", body: JSON.stringify(body) });
  const res = await fetch(path, init);
  if (!res.ok) throw new Error((await res.json()).error);
  return res.json();
}

// File names are untrusted: only ever set as text.
function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function size(bytes) {
  const a = Math.abs(bytes);
  if (a >= 1e9) return (bytes / 1e9).toFixed(1) + " GB";
  return (bytes / 1e6).toFixed(a >= 1e7 || a === 0 ? 0 : 1) + " MB";
}

function finder(item) {
  const b = el("button", "Show in Finder", "finder");
  b.onclick = () => api("/api/reveal", { id: item.id, file: item.file }).catch(fail);
  return b;
}

function fail(err) {
  $("#progress").textContent = "Could not do that: " + err.message;
}

function bar(percent) {
  const p = el("progress");
  p.max = 100;
  p.value = percent;
  return p;
}

function row(item) {
  const li = el("li");
  const line = el("div", undefined, "row");
  const open = item.dir && !item.denied && !item.empty;
  const name = el(open ? "button" : "span", item.name, "name");
  name.title = item.name;
  line.append(name);
  if (item.denied) line.append(el("em", "no permission"));
  if (item.percent !== undefined) line.append(bar(item.percent), el("span", item.percent + "%", "pct"));
  line.append(el("span", size(item.bytes), "size"));
  line.append(item.dir || item.file ? finder(item) : el("span"));
  li.append(line);
  if (open) {
    name.setAttribute("aria-expanded", "false");
    name.onclick = async () => {
      const list = li.querySelector("ul");
      if (list) list.hidden = !list.hidden;
      else li.append(await children(item.id));
      name.setAttribute("aria-expanded", String(!li.querySelector("ul").hidden));
    };
  }
  return li;
}

async function children(id) {
  const data = await api("/api/tree?id=" + id);
  const ul = el("ul");
  ul.append(...data.rows.map(row));
  return ul;
}

async function showFolders() {
  const ul = await children(0);
  ul.id = "tree";
  $("#tree").replaceWith(ul);
  const { files } = await api("/api/biggest");
  $("#biggest ul").replaceChildren(...files.map((f) => row({ ...f, name: f.path })));
}

async function showTools() {
  const { groups } = await api("/api/groups");
  const whole = groups.reduce((n, g) => n + g.bytes, 0) || 1;
  $("#tools").replaceChildren(...groups.map((g) => {
    const d = el("details");
    const s = el("summary", undefined, "row");
    const percent = Math.round(1000 * g.bytes / whole) / 10;
    s.append(el("span", g.name, "name"), bar(percent), el("span", percent + "%", "pct"), el("span", size(g.bytes), "size"));
    const ul = el("ul");
    ul.append(...g.items.map((i) => row({ ...i, name: i.path, dir: true, empty: true })));
    if (!g.items.length) ul.append(el("li", "Everything that fits no other group. See Folders."));
    d.append(s, ul);
    return d;
  }));
}

function when(name) {
  const m = name.match(/scan-(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)/);
  return new Date(m[1], m[2] - 1, m[3], m[4], m[5], m[6]).toLocaleString();
}

async function showGrowth() {
  const { snapshots } = await api("/api/snapshots");
  const earlier = snapshots.slice(1); // the newest one is this scan
  const select = $("#since");
  const chosen = earlier.includes(select.value) ? select.value : earlier[0];
  select.replaceChildren(...earlier.map((n) => Object.assign(el("option", when(n)), { value: n })));
  const list = $("#changes");
  select.parentElement.hidden = !chosen;
  if (!chosen) {
    list.replaceChildren(el("li", "Only one scan so far. Scan again later to see what grew."));
    return;
  }
  select.value = chosen;
  const { rows } = await api("/api/diff?since=" + encodeURIComponent(chosen));
  list.replaceChildren(...rows.map((r) => {
    const li = el("li");
    const line = el("div", undefined, "row");
    line.append(el("span", r.path, "name"));
    if (r.new) line.append(el("em", "new or was under 10 MB"));
    line.append(el("span", (r.change > 0 ? "+" : "") + size(r.change), "size " + (r.change > 0 ? "up" : "down")));
    line.append(el("span", "now " + size(r.bytes), "size"));
    line.append(r.id === null ? el("span", "gone") : finder({ id: r.id }));
    li.append(line);
    return li;
  }));
  if (!rows.length) list.append(el("li", "No folder changed by 1 MB or more."));
}

function facts(pairs) {
  return pairs.map(([k, v]) => {
    const d = el("div");
    d.append(el("dt", k), el("dd", v));
    return d;
  });
}

function showStatus(s) {
  const d = s.disk;
  $("#disk").replaceChildren(...facts([["Total", size(d.total)], ["Used", size(d.used)], ["Free", size(d.free)]]));
  $("#usedbar").setAttribute("width", 100 * d.used / d.total);
  $("#rescan").disabled = s.state === "scanning";
  const p = s.progress;
  $("#progress").textContent =
    s.state === "scanning" ? `Scanning... ${p.files.toLocaleString()} files, ${size(p.bytes)}, ${Math.round(s.seconds)} s`
    : s.state === "error" ? "Scan failed: " + s.error
    : s.state === "done" ? `Measured ${size(s.measured)} in ${s.files.toLocaleString()} files. Took ${s.seconds} s.`
    : "";
  const box = $("#other div");
  if (s.measured === undefined) return;
  const lines = [];
  if (s.data_gap !== null) {
    lines.push(s.data_gap >= 0
      ? `Used on your data volume but not measured: ${size(s.data_gap)} (unreadable folders, snapshots, disk bookkeeping).`
      : `The folders add up to ${size(-s.data_gap)} more than the disk really uses, because copied files can share the same space.`);
  }
  for (const v of d.volumes.filter((v) => !v.data)) {
    lines.push(`${v.name === "VM" ? "Swap (VM)" : v.name} volume: ${size(v.bytes)}`);
  }
  lines.push(`Local snapshots: ${d.local_snapshots ?? "unknown"}`);
  if (d.swap) lines.push(`Swap in use: ${d.swap}`);
  lines.push(`Folders with no permission: ${s.denied.length}`);
  const list = el("ul", undefined, "plain");
  list.append(...s.denied.map((p) => el("li", p)));
  box.replaceChildren(...lines.map((t) => el("p", t)), list);
}

const views = { folders: showFolders, tools: showTools, grew: showGrowth };
let ready = false;

function view() {
  return $('[role=tab][aria-selected="true"]').dataset.view;
}

for (const tab of document.querySelectorAll("[role=tab]")) {
  tab.onclick = () => {
    for (const t of document.querySelectorAll("[role=tab]")) {
      t.setAttribute("aria-selected", String(t === tab));
      $("#" + t.dataset.view).hidden = t !== tab;
    }
    if (ready && tab.dataset.view !== "folders") views[tab.dataset.view]().catch(fail);
  };
}
$("#since").onchange = () => showGrowth().catch(fail);
$("#rescan").onclick = async () => {
  await api("/api/scan", {});
  ready = false;
  poll();
};

async function poll() {
  try {
    const s = await api("/api/status");
    showStatus(s);
    if (s.state === "scanning") return void setTimeout(poll, 500);
    if (s.measured !== undefined) {
      ready = true;
      await showFolders();
      if (view() !== "folders") await views[view()]();
    }
  } catch (err) {
    fail(err);
  }
}
poll();

"use strict";
const token = location.hash.slice(1) || sessionStorage.getItem("token") || "";
sessionStorage.setItem("token", token);
history.replaceState(null, "", "/");

const $ = (s) => document.querySelector(s);
const selected = new Map(); // path -> row
const expanded = new Set(); // folder ids open in the tree
let folder = 0;
let ready = false;
let pending = null; // confirm id from the last preview

async function api(path, body) {
  const init = { headers: { "X-Token": token } };
  if (body !== undefined) Object.assign(init, { method: "POST", body: JSON.stringify(body) });
  const res = await fetch(path, init);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error);
  return data;
}

// File names are untrusted: only ever set as text.
function el(tag, props, ...kids) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids);
  return node;
}

function size(bytes) {
  const a = Math.abs(bytes);
  if (a >= 1e9) return (bytes / 1e9).toFixed(1) + " GB";
  return (bytes / 1e6).toFixed(a >= 1e7 || a === 0 ? 0 : 1) + " MB";
}

function notice(...content) {
  $("#notice").hidden = !content.length;
  $("#notice").replaceChildren(...content);
}

function fail(err) {
  notice(el("p", { textContent: "Could not do that: " + err.message }));
}

function button(text, label, action, cls = "btn small") {
  const b = el("button", { type: "button", className: cls, textContent: text });
  b.setAttribute("aria-label", label);
  b.onclick = () => Promise.resolve(action()).catch(fail);
  return b;
}

function meter(percent) {
  const p = el("progress", { max: 100, value: percent });
  p.setAttribute("aria-hidden", "true");
  return p;
}

/* One row. opts: label, sub, percent, extra (nodes before the size), expand (bool) */
function row(item, opts = {}) {
  const label = opts.label ?? item.name ?? item.path;
  const li = el("li");
  const line = el("div", { className: "row" });
  li.dataset.text = (label + " " + (item.path ?? "")).toLowerCase();

  const movable = item.path && !item.lock && item.id !== null;
  if (movable) {
    const box = el("input", { type: "checkbox", checked: selected.has(item.path) });
    box.setAttribute("aria-label", "Select " + label);
    box.dataset.path = item.path;
    box.onchange = () => {
      if (box.checked) selected.set(item.path, item);
      else selected.delete(item.path);
      showSelection();
    };
    line.append(box);
  } else {
    line.append(el("span", { className: "lockicon", textContent: item.lock ? "\u{1F512}\uFE0E" : "", title: item.lock ?? "" }));
  }

  const open = opts.expand && item.dir && !item.denied && !item.empty;
  let chevron = null;
  if (opts.expand) {
    chevron = open ? button("\u203A", "Expand " + label, () => toggle(), "chevron") : el("span", { className: "chevron" });
    line.append(chevron);
  }
  const title = open
    ? button(label, "Open " + label, () => showFolder(item.id), "link")
    : el("span", { textContent: label });
  title.title = item.path ?? label;
  const sub = [item.lock && "Protected: " + item.lock, item.denied && "No permission", opts.sub].filter(Boolean).join(". ");
  line.append(el("div", { className: "name" }, title, ...(sub ? [el("small", { textContent: sub })] : [])));

  if (opts.percent !== undefined) {
    line.append(meter(opts.percent), el("span", { className: "pct", textContent: opts.percent + "%" }));
  }
  line.append(...(opts.extra ?? []), el("span", { className: "size", textContent: size(item.bytes) }));

  const actions = el("span", { className: "actions" });
  if (item.path && item.id !== null) {
    actions.append(button("Show", "Show " + label + " in Finder", () => api("/api/reveal", { id: item.id, file: item.file })));
  }
  if (movable) actions.append(button("Move to Trash", "Move " + label + " to Trash", () => askToTrash([item]), "btn small trash"));
  line.append(actions);
  li.append(line);

  async function toggle() {
    let list = li.querySelector(":scope > ul");
    if (list) list.hidden = !list.hidden;
    else li.append((list = await children(item.id)));
    chevron.setAttribute("aria-expanded", String(!list.hidden));
    if (list.hidden) expanded.delete(item.id);
    else expanded.add(item.id);
    applyFilter();
  }
  if (open) {
    chevron.setAttribute("aria-expanded", "false");
    if (expanded.has(item.id)) toggle().catch(fail);
  }
  return li;
}

const treeRow = (item) => row(item, { percent: item.percent, expand: true });
const empty = (text) => el("li", { className: "empty", textContent: text });

async function children(id) {
  const data = await api("/api/tree?id=" + id);
  return el("ul", {}, ...(data.rows.length ? data.rows.map(treeRow) : [empty("This folder is empty.")]));
}

async function showFolder(id) {
  let data;
  try {
    data = await api("/api/tree?id=" + id);
  } catch {
    data = await api("/api/tree?id=0"); // the folder is gone, go back to the top
    id = 0;
  }
  folder = id;
  $("#crumbs").replaceChildren(...data.crumbs.map((c, i) => {
    const b = button(c.name, "Go to " + c.name, () => showFolder(c.id), "link");
    if (i === data.crumbs.length - 1) b.setAttribute("aria-current", "page");
    return el("li", {}, b);
  }));
  $("#tree").replaceChildren(...(data.rows.length ? data.rows.map(treeRow) : [empty("This folder is empty.")]));
  applyFilter();
}

async function showFolders() {
  await showFolder(folder);
  const { files } = await api("/api/biggest");
  $("#biggest ul").replaceChildren(...(files.length
    ? files.map((f) => row(f, { label: f.path }))
    : [empty("No file of 100 MB or more.")]));
  applyFilter();
}

async function showTools() {
  const { groups } = await api("/api/groups");
  const whole = groups.reduce((n, g) => n + g.bytes, 0) || 1;
  const open = new Set([...document.querySelectorAll("#tools details[open]")].map((d) => d.dataset.name));
  $("#tools").replaceChildren(...groups.map((g) => {
    const percent = Math.round((1000 * g.bytes) / whole) / 10;
    const d = el("details", { className: "card", open: open.has(g.name) });
    d.dataset.name = g.name;
    d.append(
      el("summary", {}, el("span", { className: "name", textContent: g.name }), meter(percent),
        el("span", { className: "pct", textContent: percent + "%" }), el("span", { className: "size", textContent: size(g.bytes) })),
      el("ul", { className: "list" }, ...(g.items.length
        ? g.items.map((i) => row(i, { label: i.path }))
        : [empty("Everything that fits no other group. Use the Folders view.")])));
    return d;
  }));
  applyFilter();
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
  select.replaceChildren(...earlier.map((n) => el("option", { value: n, textContent: when(n) })));
  select.parentElement.hidden = !chosen;
  const list = $("#changes");
  if (!chosen) {
    list.replaceChildren(empty("Only one scan so far. Scan again later to see what grew."));
    return;
  }
  select.value = chosen;
  const { rows } = await api("/api/diff?since=" + encodeURIComponent(chosen));
  list.replaceChildren(...(rows.length ? rows.map((r) => row(r, {
    label: r.path,
    sub: [r.new && "New or was under 10 MB", r.id === null && "Gone now"].filter(Boolean).join(". "),
    extra: [el("span", { className: "size " + (r.change > 0 ? "up" : "down"), textContent: (r.change > 0 ? "+" : "") + size(r.change) })],
  })) : [empty("No folder changed by 1 MB or more.")]));
  applyFilter();
}

/* Suggestions */
const date = (seconds) => new Date(seconds * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });

function checkbox(label, items) {
  const box = el("input", { type: "checkbox", checked: items.every((i) => selected.has(i.path)) });
  box.setAttribute("aria-label", "Select " + label);
  box.dataset.paths = JSON.stringify(items.map((i) => i.path));
  box.onchange = () => {
    for (const i of items) box.checked ? selected.set(i.path, i) : selected.delete(i.path);
    showSelection();
  };
  return box;
}

const show = (label, item) => button("Show", "Show " + label + " in Finder", () => api("/api/reveal", { id: item.id, file: item.file }));

function card(label, parts, lines, bytes, actions, box) {
  const li = el("li", {}, el("div", { className: "row suggestion" },
    box ?? el("span", { className: "lockicon" }),
    el("div", { className: "name" }, el("strong", { textContent: label }), ...lines.map((t) => el("small", { textContent: t }))),
    el("span", { className: "size", textContent: size(bytes) }),
    el("span", { className: "actions" }, ...actions)));
  li.dataset.text = [label, ...parts].join(" ").toLowerCase();
  return li;
}

function suggestionRow(s) {
  const more = s.items.length > 1 ? `, with ${s.items.length - 1} shared model file(s)` : "";
  const trash = button("Move to Trash", "Move " + s.name + " to Trash", () => askToTrash(s.items), "btn small trash");
  return card(s.name, [s.where], [
    s.where + more,
    "Why: " + s.why,
    "If deleted: " + s.effect,
    `Last changed ${date(s.changed)}. Last opened ${s.opened ? "about " + date(s.opened) : "unknown"}.`,
  ], s.bytes, [show(s.name, s.items[0]), trash], checkbox(s.name, s.items));
}

function group(id, title, intro, total, rows, none) {
  const head = el("h2", { id, textContent: title });
  if (total !== null) head.append(el("span", { className: "size", textContent: size(total) }));
  const section = el("div", { className: "group" }, head, el("p", { className: "muted", textContent: intro }),
    el("div", { className: "card" }, el("ul", { className: "list" }, ...(rows.length ? rows : [empty(none)]))));
  section.setAttribute("role", "group");
  section.setAttribute("aria-labelledby", id);
  return section;
}

async function showSuggestions() {
  const panel = $("#suggest");
  if (!panel.childElementCount) panel.replaceChildren(el("p", { className: "muted", textContent: "Looking for things to delete..." }));
  const found = await api("/api/suggestions");
  const groups = [
    group("g-safe", "Safe to clear", "Built or downloaded again when needed. Nothing is selected for you.",
      found.safe.total, found.safe.rows.map(suggestionRow), "Nothing of 100 MB or more."),
    group("g-check", "Check first", "You may still want these. Read what happens before you delete one.",
      found.check.total, found.check.rows.map(suggestionRow), "Nothing of 100 MB or more."),
  ];
  if (found.temp.length) {
    groups.push(group("g-temp", "Temporary build copies", "For information only. The task that made a copy removes it, so they cannot be moved from here.",
      found.temp.reduce((n, t) => n + t.bytes, 0), found.temp.map((t) => card(t.path.split("/").pop(), [t.path], [
        t.path,
        t.in_use ? "In use, wait. Removed by its own task." : "Not open right now, but its task may still need it.",
      ], t.bytes, [show(t.path, t)])), ""));
  }
  if (found.look.length) {
    groups.push(group("g-look", "Worth a look", "These grew since the last scan. Disk Scanner does not know what they are, so it makes no claim that they can be deleted.",
      null, found.look.map((r) => card(r.where, [r.path], [`Grew by ${size(r.change)} since the last scan.`], r.bytes, [show(r.where, r)])), ""));
  }
  panel.replaceChildren(el("p", { className: "muted note", textContent: "\"Last opened\" is approximate: macOS does not record it exactly." }), ...groups);
  applyFilter();
}

/* Selection and Trash */
function picked() {
  // A selected folder already includes what is inside it.
  const paths = [...selected.keys()];
  return paths.filter((p) => !paths.some((o) => p !== o && p.startsWith(o + "/"))).map((p) => selected.get(p));
}

function showSelection() {
  const items = picked();
  $("#selection").hidden = !items.length;
  $("#picked").textContent = `${items.length} selected, ${size(items.reduce((n, i) => n + i.bytes, 0))}`;
  for (const box of document.querySelectorAll("input[type=checkbox][data-path]")) box.checked = selected.has(box.dataset.path);
  for (const box of document.querySelectorAll("input[type=checkbox][data-paths]")) box.checked = JSON.parse(box.dataset.paths).every((p) => selected.has(p));
}

async function askToTrash(items) {
  notice(el("p", { textContent: `Checking ${items.length} item(s)...` }));
  const plan = await api("/api/preview", { items: items.map((i) => ({ id: i.id, file: i.file })) });
  notice();
  pending = plan.confirm;
  const ok = plan.items.filter((i) => !i.blocked).length;
  $("#confirmlist").replaceChildren(...plan.items.map((i) => el("li", { className: i.blocked ? "blocked" : "" },
    el("code", { textContent: i.path }),
    el("p", { textContent: `${size(i.bytes)}. Last changed ${i.changed ? new Date(i.changed * 1000).toLocaleString() : "unknown"}.` }),
    el("p", { textContent: i.blocked ? "Will not be moved: " + i.blocked : i.what }))));
  $("#confirmtitle").textContent = ok ? `Move ${ok} item(s), ${size(plan.total)}, to Trash?` : "Nothing can be moved";
  $("#doit").disabled = !ok;
  $("#confirm").showModal();
  $("#cancel").focus();
}

async function moveToTrash() {
  const confirm = pending;
  pending = null;
  $("#confirm").close();
  notice(el("p", { textContent: "Moving to Trash..." }));
  const { results } = await api("/api/trash", { confirm });
  const moved = results.filter((r) => r.ok);
  const failed = results.filter((r) => !r.ok);
  selected.clear();
  showSelection();
  await refresh();
  const lines = [el("p", { textContent: moved.length
    ? `Moved ${moved.length} item(s), ${size(moved.reduce((n, r) => n + r.bytes, 0))}, to Trash. Space is freed after you empty the Trash in Finder.`
    : "Nothing was moved." })];
  lines.push(...failed.map((r) => el("p", { className: "up", textContent: `Not moved: ${r.path}. ${r.error}` })));
  if (moved.length) lines.push(button("Open Trash", "Open Trash in Finder", () => api("/api/open-trash", {})));
  notice(...lines);
}

/* Summary */
const SEGMENTS = [["AI models", "ai", "AI models"], ["Build files", "build", "Build output"],
  ["Caches", "cache", "Package caches"], ["Apps", "apps", "Apps and tools"]];

async function showUsage(disk) {
  let parts = [["Used", "other", disk.used]];
  if (ready) {
    const { groups } = await api("/api/groups");
    const sum = groups.reduce((n, g) => n + g.bytes, 0);
    const scale = sum > disk.used ? disk.used / sum : 1; // shared copies can add up to more than is used
    parts = SEGMENTS.map(([label, cls, name]) => [label, cls, scale * (groups.find((g) => g.name === name)?.bytes ?? 0)]);
    parts.push(["Other", "other", disk.used - parts.reduce((n, p) => n + p[2], 0)]);
  }
  parts.push(["Free", "free", disk.free]);
  let x = 0;
  $("#usage").replaceChildren(...parts.map(([, cls, bytes]) => {
    const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
    const width = (1000 * bytes) / disk.total;
    for (const [k, v] of Object.entries({ x, y: 0, width: Math.max(width - 1.5, 0), height: 10, class: cls })) rect.setAttribute(k, v);
    x += width;
    return rect;
  }));
  $("#legend").replaceChildren(...parts.map(([label, cls, bytes]) =>
    el("li", {}, el("i", { className: cls }), `${label} `, el("b", { textContent: size(bytes) }))));
}

async function showStatus(s) {
  const d = s.disk;
  $("#used").textContent = size(d.used) + " used";
  $("#of").textContent = `of ${size(d.total)}. ${size(d.free)} free.`;
  $("#rescan").disabled = s.state === "scanning";
  $("#loading").hidden = !(s.state === "scanning" && s.measured === undefined);
  const p = s.progress;
  $("#progress").textContent =
    s.state === "scanning" ? `Scanning... ${p.files.toLocaleString()} files, ${size(p.bytes)}, ${Math.round(s.seconds)} s`
    : s.state === "error" ? "Scan failed: " + s.error
    : s.state === "done" ? `Measured ${size(s.measured)} in ${s.files.toLocaleString()} files. Scan took ${s.seconds} s.`
    : "";
  ready = s.state === "done";
  await showUsage(d);
  if (s.measured === undefined) return;
  const lines = [];
  if (s.data_gap !== null) {
    lines.push(s.data_gap >= 0
      ? `Used on your data volume but not measured: ${size(s.data_gap)} (unreadable folders, snapshots, disk bookkeeping).`
      : `The folders add up to ${size(-s.data_gap)} more than the disk really uses, because copied files can share the same space.`);
  }
  for (const v of d.volumes.filter((v) => !v.data)) lines.push(`${v.name === "VM" ? "Swap (VM)" : v.name} volume: ${size(v.bytes)}`);
  lines.push(`Local snapshots: ${d.local_snapshots ?? "unknown"}`);
  if (d.swap) lines.push(`Swap in use: ${d.swap}`);
  lines.push(`Folders with no permission: ${s.denied.length}`);
  $("#other div").replaceChildren(...lines.map((t) => el("p", { textContent: t })),
    el("ul", { className: "plain" }, ...s.denied.map((path) => el("li", { textContent: path }))));
}

const views = { folders: showFolders, tools: showTools, grew: showGrowth, suggest: showSuggestions };
const current = () => $('[role=tab][aria-selected="true"]').dataset.view;

async function refresh() {
  await showStatus(await api("/api/status"));
  if (ready) await views[current()]();
}

function applyFilter() {
  const q = $("#filter").value.trim().toLowerCase();
  // Deepest first, so a parent stays visible when something inside it matches.
  for (const li of [...document.querySelectorAll("[role=tabpanel] li[data-text]")].reverse()) {
    li.hidden = !!q && !li.dataset.text.includes(q) && !li.querySelector("li[data-text]:not([hidden])");
  }
}

const tabs = [...document.querySelectorAll("[role=tab]")];
tabs.forEach((tab, n) => {
  tab.onclick = () => {
    for (const t of tabs) {
      t.setAttribute("aria-selected", String(t === tab));
      t.tabIndex = t === tab ? 0 : -1;
      $("#" + t.dataset.view).hidden = t !== tab;
    }
    if (ready) views[tab.dataset.view]().catch(fail);
  };
  tab.onkeydown = (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (!step) return;
    const next = tabs[(n + step + tabs.length) % tabs.length];
    next.focus();
    next.click();
  };
});

$("#filter").oninput = applyFilter;
$("#since").onchange = () => showGrowth().catch(fail);
$("#clear").onclick = () => { selected.clear(); showSelection(); };
$("#trashpicked").onclick = () => askToTrash(picked()).catch(fail);
$("#cancel").onclick = () => $("#confirm").close();
$("#doit").onclick = () => moveToTrash().catch(fail);
$("#opentrash").onclick = () => api("/api/open-trash", {}).catch(fail);
$("#rescan").onclick = async () => {
  await api("/api/scan", {}).catch(fail);
  selected.clear();
  expanded.clear();
  folder = 0;
  ready = false;
  $("#suggest").replaceChildren();
  showSelection();
  notice();
  poll();
};

async function poll() {
  try {
    const s = await api("/api/status");
    if (s.version !== 3) {
      notice(el("p", { textContent: "Disk Scanner was updated. Close its Terminal window and open DiskScanner.command again." }));
      return;
    }
    await showStatus(s);
    if (s.state === "scanning") return void setTimeout(poll, 500);
    if (ready) await views[current()]();
  } catch (err) {
    fail(err);
  }
}
poll();

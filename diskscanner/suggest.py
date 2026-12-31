"""What can probably be deleted. Read-only: it only offers items that `trash.py` would accept.

Only a folder that matches a line in RULES is ever suggested. Nothing else is called safe.
"""

import os
from concurrent.futures import ThreadPoolExecutor
from fnmatch import fnmatchcase

from . import report, trash

MINIMUM = 100_000_000
SAFE, CHECK = "safe", "check"  # "Safe to clear" and "Check first"
HUB = ".cache/huggingface/hub"  # models share files in its "blobs" folder
NODE_LOCKS = (
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lock",
    "bun.lockb",
)

AGAIN = "Downloaded again when next needed (needs internet)."
BUILD = "Rebuilt by the next build. The first build is slower."

# (pattern under your home folder, level, name, why, what happens, files that must sit beside it)
# "*" is one folder. "**/" is any project folder. {n} = folder name, {p} = the folder above it.
# First matching line wins.
RULES = [
    (
        ".cache/uv/archive-v0",
        SAFE,
        "uv package cache",
        "Unpacked Python packages that uv keeps to install faster.",
        "Existing environments keep working. " + AGAIN,
        (),
    ),
    (
        ".cache/hermes-pycache",
        SAFE,
        "Python compiled files (Hermes)",
        "Compiled copies Python writes while running.",
        "Python writes them again. The first start is a little slower.",
        (),
    ),
    (
        ".npm/_cacache",
        SAFE,
        "npm download cache",
        "Packages npm has already downloaded.",
        AGAIN,
        (),
    ),
    (
        ".npm/_npx",
        SAFE,
        "npx downloaded tools",
        "Tools that npx fetched to run once.",
        AGAIN,
        (),
    ),
    (
        "Library/Caches/pip",
        SAFE,
        "pip download cache",
        "Python packages already downloaded.",
        AGAIN,
        (),
    ),
    (
        "Library/Caches/Homebrew",
        SAFE,
        "Homebrew download cache",
        "Installers Homebrew has already used.",
        AGAIN,
        (),
    ),
    (
        "Library/Caches/trivy",
        SAFE,
        "Trivy vulnerability database",
        "Database the security scanner downloads.",
        AGAIN,
        (),
    ),
    (
        ".nuget/packages",
        SAFE,
        ".NET package cache",
        "NuGet packages unpacked for your .NET projects.",
        "Restored by the next .NET restore or build (needs internet). Private feeds must still be reachable.",
        (),
    ),
    (
        ".local/share/NuGet/http-cache",
        SAFE,
        ".NET download cache",
        "Copies of NuGet downloads.",
        AGAIN,
        (),
    ),
    (
        ".cargo/registry",
        SAFE,
        "Rust package cache",
        "Crates that Cargo has downloaded.",
        AGAIN,
        (),
    ),
    (
        ".cargo/registry/cache",
        SAFE,
        "Rust downloaded crates",
        "Compressed copies of downloaded crates.",
        AGAIN,
        (),
    ),
    (
        "Library/Caches/Google/Chrome",
        SAFE,
        "Chrome web cache",
        "Copies of web pages and images Chrome keeps.",
        "Chrome downloads them again. Sites may open a little slower once.",
        (),
    ),
    (
        ".cargo/*-target",
        SAFE,
        "Shared Rust build folder: {n}",
        "Build output shared by Rust projects.",
        BUILD,
        (),
    ),
    (
        ".cache/huggingface/xet",
        SAFE,
        "Hugging Face transfer cache",
        "Pieces kept from model downloads. Models stay.",
        AGAIN,
        (),
    ),
    (
        "Library/Application Support/Code/CachedExtensionVSIXs",
        SAFE,
        "VS Code extension installers",
        "Installer files of extensions that are already installed.",
        "Extensions stay installed. " + AGAIN,
        (),
    ),
    (
        "**/target",
        SAFE,
        "{p}: Rust build output",
        "Made by building the project.",
        BUILD,
        ("Cargo.toml",),
    ),
    (
        "**/bin",
        SAFE,
        "{p}: .NET build output",
        "Made by building the project.",
        BUILD,
        ("*.csproj", "*.fsproj", "*.vbproj"),
    ),
    (
        "**/obj",
        SAFE,
        "{p}: .NET build files",
        "Made by building the project.",
        BUILD,
        ("*.csproj", "*.fsproj", "*.vbproj"),
    ),
    (
        "**/node_modules",
        CHECK,
        "{p}: Node packages",
        "Installed from the project's lock file.",
        "The project will not run until you do npm (or pnpm, yarn) install (needs internet).",
        NODE_LOCKS,
    ),
    (
        "**/node_modules",
        CHECK,
        "{p}: Node packages",
        "Installed packages, with no lock file beside them.",
        "Installing again may give different versions.",
        ("package.json",),
    ),
    (
        "**/.venv",
        CHECK,
        "{p}: Python environment",
        "A project's installed Python packages.",
        "Anything running from it stops until you create it again (uv sync or pip install).",
        (),
    ),
    (
        "Library/Caches/com.nousresearch.hermes-bundled.ShipIt",
        CHECK,
        "Hermes update being installed",
        "A downloaded app update. It may be waiting to install.",
        "Quit Hermes first. A waiting update is lost and downloaded again.",
        (),
    ),
    (
        "Library/Caches/hermesbundled-updater",
        CHECK,
        "Hermes update download",
        "A downloaded app update. It may be waiting to install.",
        "Quit Hermes first. A waiting update is lost and downloaded again.",
        (),
    ),
    (
        "Library/Caches/comfyui-desktop-2-updater",
        CHECK,
        "ComfyUI update download",
        "A downloaded app update. It may be waiting to install.",
        "A waiting update is lost and downloaded again.",
        (),
    ),
    (
        "Library/Caches/ms-playwright",
        CHECK,
        "Playwright test browsers",
        "Browsers used for automated tests.",
        "Tests fail until you run: playwright install.",
        (),
    ),
    (
        HUB + "/models--*",
        CHECK,
        "AI model {m}",
        "A downloaded AI model. A local app may still use it.",
        "That app downloads it again, if it is still online (needs internet).",
        (),
    ),
    (
        "ComfyUI-Shared/models/*",
        CHECK,
        "ComfyUI models: {n}",
        "Image and video models used by ComfyUI.",
        "Workflows that use them fail until you download them again.",
        (),
    ),
    (
        ".lmstudio/models/*",
        CHECK,
        "LM Studio models: {n}",
        "Models downloaded in LM Studio.",
        "You must download them again.",
        (),
    ),
    (
        ".ollama/models",
        CHECK,
        "Ollama models",
        "Every model Ollama has pulled.",
        "Each one must be pulled again. Models you made yourself are lost.",
        (),
    ),
    (
        ".local/share/hub-dropped",
        CHECK,
        "Old agent hub backups",
        "Backups kept when parts of the hub were removed. Includes settings backups.",
        "You cannot restore those old settings.",
        (),
    ),
    (
        ".local/share/hub-dropped/*",
        CHECK,
        "Old hub backup: {n}",
        "A backup kept when a part of the hub was removed.",
        "You cannot restore that old setup.",
        (),
    ),
    (
        "Library/Application Support/Claude/vm_bundles",
        CHECK,
        "Claude app virtual machine",
        "WARNING: the Claude app uses this to run tasks.",
        "Quit Claude first. It downloads again, and anything saved only inside it is lost.",
        (),
    ),
]


def _match(pattern, parts):
    if pattern.startswith("**/"):
        name, above = pattern[3:], parts[:-1]
        # Not inside an app, Library, a hidden folder or another project's packages.
        return (
            parts[-1] == name
            and bool(above)
            and above[0] != "Library"
            and not any(
                p.startswith(".") or p.endswith(".app") or p == "node_modules"
                for p in above
            )
        )
    want = pattern.split("/")
    return len(want) == len(parts) and all(map(fnmatchcase, parts, want))


def _rule(parts, path):
    beside = None
    for rule in RULES:
        if not _match(rule[0], parts):
            continue
        needs = rule[5]
        if needs:
            if beside is None:
                try:
                    beside = os.listdir(os.path.dirname(path))
                except OSError:
                    beside = []
            if not any(fnmatchcase(n, need) for n in beside for need in needs):
                continue
        return rule
    return None


def _shared_blobs(hub):
    """{real blob path: the model folders that link to it}."""
    used = {}
    try:
        models = [n for n in os.listdir(hub) if n.startswith("models--")]
    except OSError:
        return used
    blobs = os.path.join(hub, "blobs") + "/"
    for model in models:
        for folder, dirs, files in os.walk(os.path.join(hub, model)):
            for name in dirs + files:
                path = os.path.join(folder, name)
                if os.path.islink(path):
                    target = os.path.realpath(path)
                    if target.startswith(blobs):
                        used.setdefault(target, set()).add(model)
    return used


def _candidates(tree, home, minimum):
    """Rule matches as (folder path, rule, items), parents first."""
    out, hub_path = [], None
    for i, path in enumerate(tree.paths()):
        shown = report.display(path)
        if i in tree.gone or not shown.startswith(home + "/"):
            continue
        rel = shown[len(home) + 1 :]
        if rel == HUB:
            hub_path = path
        model = rel.startswith(HUB + "/models--")
        if (
            tree.total[i] < minimum and not model
        ):  # a model can keep its weight outside its folder
            continue
        rule = _rule(rel.split("/"), path)
        if rule:
            out.append((path, rule, [(i, None, path, tree.total[i])]))
    if hub_path:
        used = _shared_blobs(hub_path)
        big = {os.path.join(tree.path(d), n): (d, n, s) for d, n, s in tree.big}
        for path, _, items in out:
            for blob, models in used.items():
                if models == {os.path.basename(path)} and blob in big:
                    d, name, size = big[blob]
                    items.append((d, name, blob, size))
        for _, _, items in out:
            items[1:] = sorted(items[1:], key=lambda x: -x[3])
    return sorted(out, key=lambda c: len(c[0]))


def _inspect(guard, device, items):
    """Facts for every item, or None if the guard would refuse any of them."""
    facts = []
    for _, _, path, _ in items:
        if guard.reason(report.display(path)):
            return None
        try:
            fact = trash.inspect(path, device)
        except OSError:
            return None
        if fact["problem"]:
            return None
        facts.append(fact)
    return facts


def _label(text, path):
    name = os.path.basename(path)
    return text.format(
        n=name,
        p=os.path.basename(os.path.dirname(path)),
        m=name.removeprefix("models--").replace("--", "/"),
    )


def _in_use(path, opened):
    if opened is None:
        return None
    key = path.casefold()
    return any(
        f.casefold() == key or f.casefold().startswith(key + "/") for f in opened
    )


def _temporary(tree, tmp, opened, minimum):
    """Big things in the temporary folders. Information only, never offered."""
    roots = {tmp, "/private/tmp"}
    rows = []
    for i, path in enumerate(tree.paths()):
        if i and i not in tree.gone and tree.total[i] >= minimum:
            shown = report.display(path)
            if os.path.dirname(shown) in roots:
                rows.append(
                    {
                        "id": i,
                        "file": None,
                        "path": shown,
                        "bytes": tree.total[i],
                        "in_use": _in_use(shown, opened),
                    }
                )
    return sorted(rows, key=lambda r: -r["bytes"])


def _grew(tree, home, snapshot, known, minimum, top=10):
    """Big folders no rule knows that grew since the last scan. No claim about safety."""
    if not snapshot:
        return []
    rows = []
    for change in report.diff(tree, snapshot, minimum=minimum, top=len(tree.names)):
        path = change["path"]
        shown = report.display(path)
        if (
            change["change"] < minimum
            or change["bytes"] < minimum
            or not shown.startswith(home + "/")
        ):
            continue
        if any(
            k == path or k.startswith(path + "/") or path.startswith(k + "/")
            for k in known
        ):
            continue
        i = tree.find(path)
        if i is not None:
            rows.append(
                {
                    "id": i,
                    "file": None,
                    "path": shown,
                    "where": "~" + shown[len(home) :],
                    "bytes": change["bytes"],
                    "change": change["change"],
                }
            )
    return rows[:top]


def _totals(rows):
    rows.sort(key=lambda r: -r["bytes"])
    return {"rows": rows, "total": sum(r["bytes"] for r in rows)}


def suggestions(tree, home, tmp, guard, opened, snapshot=None, minimum=MINIMUM):
    device = os.lstat(tree.root).st_dev
    candidates = _candidates(tree, home, minimum)
    with ThreadPoolExecutor(6) as pool:
        checked = list(pool.map(lambda c: _inspect(guard, device, c[2]), candidates))
    levels, taken = {SAFE: [], CHECK: []}, []
    for (path, rule, items), facts in zip(candidates, checked):
        size = sum(x[3] for x in items)
        if not facts or size < minimum or any(path.startswith(t + "/") for t in taken):
            continue
        taken.append(path)
        _, level, name, why, effect, _ = rule
        levels[level].append(
            {
                "name": _label(name, path),
                "why": why,
                "effect": effect,
                "bytes": size,
                "where": "~" + report.display(path)[len(home) :],
                "changed": max(f["newest"] for f in facts),
                "opened": max(f["opened"] for f in facts) or None,
                "items": [
                    {"id": i, "file": n, "path": report.display(p), "bytes": s}
                    for i, n, p, s in items
                ],
            }
        )
    return {
        SAFE: _totals(levels[SAFE]),
        CHECK: _totals(levels[CHECK]),
        "temp": _temporary(tree, tmp, opened, minimum),
        "look": _grew(tree, home, snapshot, [c[0] for c in candidates], minimum),
    }


def current(found, tree):
    """The same result without what has been moved to the Trash since."""
    big = {(d, n) for d, n, _ in tree.big}
    there = lambda x: (
        x["id"] not in tree.gone and (x["file"] is None or (x["id"], x["file"]) in big)
    )
    out = dict(
        found,
        temp=[x for x in found["temp"] if there(x)],
        look=[x for x in found["look"] if there(x)],
    )
    for level in (SAFE, CHECK):
        rows = []
        for row in found[level]["rows"]:
            items = [x for x in row["items"] if there(x)]
            if items:
                moved = sum(x["bytes"] for x in row["items"]) - sum(
                    x["bytes"] for x in items
                )
                rows.append(dict(row, items=items, bytes=row["bytes"] - moved))
        out[level] = _totals(rows)
    return out

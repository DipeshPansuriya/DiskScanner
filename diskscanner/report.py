"""Grouping by tool, snapshots, growth and disk facts. Writes only its own snapshot files."""

import gzip
import json
import os
import plistlib
import re
import shutil
import subprocess
import time
from datetime import datetime

from .scan import CARGO, DOTNET

DATA_VOLUME = "/System/Volumes/Data"
MIN_DIR = 10_000_000
KEEP = 30
_SNAPSHOT = re.compile(r"scan-\d{8}-\d{6}-\d{6}\.json\.gz")

# Paths starting with "~/" are inside the home folder.
PLACES = {
    "AI models": [
        "~/.cache/huggingface",
        "~/ComfyUI-Shared",
        "~/.ollama",
        "~/.lmstudio",
        "~/.cache/lm-studio",
        "~/.cache/torch",
        "~/.cache/whisper",
    ],
    "Package caches": [
        "~/.cache/uv",
        "~/.npm",
        "~/.nuget",
        "~/.cargo/registry",
        "~/.cargo/git",
        "~/Library/Caches/Homebrew",
        "~/Library/Caches/pip",
        "~/.gradle",
        "~/.m2",
        "~/Library/pnpm",
        "~/.bun/install/cache",
        "~/Library/Caches/ms-playwright",
    ],
    "Docker": [
        "~/Library/Containers/com.docker.docker",
        "~/Library/Group Containers/group.com.docker",
        "~/.docker",
        "~/.colima",
        "~/.orbstack",
    ],
    "Logs": ["~/Library/Logs", "/Library/Logs", "/private/var/log"],
    "App data": [
        "~/Library/Application Support",
        "~/Library/Containers",
        "~/Library/Group Containers",
        "/Library/Application Support",
    ],
    "Apps and tools": ["/Applications", "/opt/homebrew", "/usr/local"],
    "Developer tools": ["~/.rustup", "~/.local", "~/.claude", "~/ComfyUI-Installs"],
    "Temporary files": ["/private/var/folders", "/private/tmp"],
    "macOS": ["/System", "/private/var/db"],
}


def display(path):
    """The path as Finder shows it (/Users/... instead of the Data volume path)."""
    return path[len(DATA_VOLUME) :] or "/" if path.startswith(DATA_VOLUME) else path


def group_list(tree, home):
    """The group of every folder: its own rule, else its parent's."""
    exact = {
        (home + p[1:] if p.startswith("~") else p): name
        for name, places in PLACES.items()
        for p in places
    }
    group = []
    for i, path in enumerate(tree.paths()):
        name, parent = tree.names[i], tree.parents[i]
        flags = tree.flags[i] | (tree.flags[parent] if i else 0)
        if (
            name in ("node_modules", ".venv")
            or (name == "target" and flags & CARGO)
            or (name in ("bin", "obj") and i and tree.flags[parent] & DOTNET)
        ):
            group.append("Build output")
        else:
            group.append(exact.get(display(path)) or (group[parent] if i else "Other"))
    return group


def groups(tree, home, top=10):
    """Every byte lands in exactly one group."""
    paths = [display(p) for p in tree.paths()]
    group = group_list(tree, home)
    inside = tree.own[:]
    for i in range(len(group) - 1, 0, -1):
        if group[tree.parents[i]] == group[i]:
            inside[tree.parents[i]] += inside[i]
    out = {}
    for i, g in enumerate(group):
        row = out.setdefault(g, {"name": g, "bytes": 0, "items": []})
        row["bytes"] += tree.own[i]
        if i and g != group[tree.parents[i]] and g != "Other" and i not in tree.gone:
            row["items"].append({"id": i, "path": paths[i], "bytes": inside[i]})
    for row in out.values():
        row["items"] = sorted(row["items"], key=lambda x: -x["bytes"])[:top]
    return sorted(out.values(), key=lambda x: -x["bytes"])


def list_snapshots(data_dir):
    """Newest first."""
    try:
        names = os.listdir(data_dir)
    except FileNotFoundError:
        return []
    return sorted((n for n in names if _SNAPSHOT.fullmatch(n)), reverse=True)


def save_snapshot(tree, data_dir, minimum=MIN_DIR):
    os.makedirs(data_dir, mode=0o700, exist_ok=True)
    dirs = {
        p: tree.total[i]
        for i, p in enumerate(tree.paths())
        if not i or tree.total[i] >= minimum
    }
    name = f"scan-{datetime.now():%Y%m%d-%H%M%S-%f}.json.gz"
    fd = os.open(
        os.path.join(data_dir, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
    )
    with os.fdopen(fd, "wb") as raw, gzip.open(raw, "wt") as f:
        json.dump({"time": time.time(), "dirs": dirs, "denied": tree.denied}, f)
    for old in list_snapshots(data_dir)[KEEP:]:
        os.remove(os.path.join(data_dir, old))  # the only removal in this app
    return name


def load_snapshot(data_dir, name):
    if not _SNAPSHOT.fullmatch(name):
        raise ValueError("unknown snapshot")
    with gzip.open(os.path.join(data_dir, name), "rt") as f:
        return json.load(f)


def diff(tree, snapshot, minimum=MIN_DIR, top=100):
    """Folders that changed, largest change first. A new folder was under `minimum` before."""
    old = snapshot["dirs"]
    now = {
        p: tree.total[i]
        for i, p in enumerate(tree.paths())
        if not i or (tree.total[i] >= minimum and i not in tree.gone)
    }
    change = {}
    for path in now.keys() | old.keys():
        size = now.get(path)
        if size is None:
            i = tree.find(path)
            size = 0 if i is None else tree.total[i]
        delta = size - old.get(path, 0)
        if abs(delta) >= minimum / 10:
            change[path] = (size, delta)
    # Hide a parent when one child folder explains nearly all of its change.
    explained = set()
    for path, (_, delta) in change.items():
        parent = os.path.dirname(path)
        if parent in change and 0.9 <= delta / change[parent][1] <= 1.1:
            explained.add(parent)
    rows = [
        {"path": p, "bytes": s, "change": d, "new": p not in old}
        for p, (s, d) in change.items()
        if p not in explained
    ]
    return sorted(rows, key=lambda r: -abs(r["change"]))[:top]


def _run(*cmd):
    return subprocess.run(cmd, capture_output=True, timeout=30, check=True).stdout


def disk_info():
    """Container totals and per-volume use, from APFS itself."""
    try:
        info = plistlib.loads(_run("diskutil", "info", "-plist", DATA_VOLUME))
        ref, device = info["APFSContainerReference"], info["DeviceIdentifier"]
        listing = plistlib.loads(_run("diskutil", "apfs", "list", "-plist", ref))
        box = listing["Containers"][0]
        total, free = box["CapacityCeiling"], box["CapacityFree"]
        volumes = [
            {
                "name": v["Name"],
                "bytes": v["CapacityInUse"],
                "data": v["DeviceIdentifier"] == device,
            }
            for v in box["Volumes"]
        ]
    except (
        OSError,
        KeyError,
        IndexError,
        subprocess.SubprocessError,
        plistlib.InvalidFileException,
    ):
        total, _, free = shutil.disk_usage("/")
        volumes = []
    try:
        lines = _run("tmutil", "listlocalsnapshots", DATA_VOLUME).decode().splitlines()
        local = sum(1 for line in lines if line.startswith("com."))
    except (OSError, subprocess.SubprocessError):
        local = None
    try:
        swap = _run("sysctl", "-n", "vm.swapusage").decode().strip()
    except (OSError, subprocess.SubprocessError):
        swap = None
    return {
        "total": total,
        "free": free,
        "used": total - free,
        "volumes": volumes,
        "local_snapshots": local,
        "swap": swap,
    }

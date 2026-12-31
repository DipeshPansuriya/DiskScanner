"""Move to Trash, behind a path guard, an in-use check and a one-time confirm id.

Nothing here deletes: the only change to the disk is `/usr/bin/trash` on an item that passed
every check, plus a line in the app's own log.
"""

import json
import os
import secrets
import stat
import subprocess
import threading
import time
from datetime import datetime

from . import report

TRASH = "/usr/bin/trash"
RECENT = 600  # seconds: anything written this recently may belong to a running job
CONFIRM_LIFE = 300

WHAT = {
    "AI models": "AI models, needs downloading again",
    "Build output": "Build files, rebuilt on next build",
    "Package caches": "Download cache, downloaded again when needed",
    "Docker": "Docker data, images and volumes may be lost",
    "Logs": "Logs, old history is lost",
    "App data": "App data, the app may lose settings or content",
    "Apps and tools": "App or installed tool, needs installing again",
    "Developer tools": "Developer tool files, may need installing again",
    "Temporary files": "Temporary files, a running tool may still need them",
}
UNKNOWN = "Unknown, check before deleting"


def _key(path):
    return os.path.normpath(path).casefold()  # the Mac disk ignores letter case


def _inside(path, folder):
    return path == folder or path.startswith(folder.rstrip("/") + "/")


STANDARD = ("Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures")


def project_roots(home, own):
    """The folders that hold this app, below the home and standard folders: projects live there."""
    top = {
        _key(p) for p in (home, f"{home}/Library", *(f"{home}/{n}" for n in STANDARD))
    }
    roots, folder = [], os.path.dirname(os.path.normpath(own))
    while _inside(_key(folder), _key(home)):
        if _key(folder) not in top:
            roots.append(folder)
        folder = os.path.dirname(folder)
    return roots


def name_reason(name):
    low = name.casefold()
    if low == ".git":
        return "Holds project history (.git)"
    if low == ".env" or low.startswith(".env.") or low.endswith(".env"):
        return "Holds secrets (.env)"
    if low == "keychains" or low.endswith((".keychain", ".keychain-db")):
        return "Holds passwords (Keychain)"
    return None


class Guard:
    """What may never be moved. Only items inside a few known places are even considered."""

    def __init__(self, home, hubs, own, tmp, projects=()):
        projects = [*project_roots(home, own), *projects]
        self.home, self.tmp = home, tmp
        h = _key(home)
        self.areas = [h, _key(tmp), "/applications", "/opt", "/private/tmp"]
        self.exact = {
            _key(p): why
            for p, why in [
                ("/", "The whole disk"),
                ("/Applications", "All your apps"),
                ("/opt", "Installed tools"),
                ("/private/tmp", "System temporary folder"),
                (tmp, "Your temporary folder itself"),
                (home, "Your home folder"),
                (f"{home}/Library", "Your Library folder"),
                *[(f"{home}/{n}", f"Your {n} folder") for n in STANDARD],
                *[(p, "All your projects") for p in projects],
            ]
        }
        self.trees = [
            (_key(p), why)
            for p, why in [
                *[
                    (f"{home}/{n}", why)
                    for n, why in (
                        (".ssh", "SSH keys"),
                        (".claude", "Claude settings"),
                        (".agents", "Agent settings"),
                        (".Trash", "Already in the Trash"),
                    )
                ],
                *[(p, "Agent hub project") for p in hubs],
                (own, "This app and its history"),
            ]
        ]
        self.library = f"{h}/library"
        self.projects = [_key(p) for p in projects]

    def reason(self, path):
        """Why `path` (as Finder shows it) is protected, or None."""
        p = _key(path)
        if p in self.exact:
            return self.exact[p]
        for folder, why in self.trees:
            if _inside(p, folder):
                return why
        for folder in [*self.exact, *(t for t, _ in self.trees)]:
            if _inside(folder, p):
                return "Contains protected folders"
        if not any(_inside(p, area) for area in self.areas):
            return "Part of macOS or another user"
        if os.path.dirname(p) == self.library:
            return "Library system folder"
        if os.path.dirname(p) in self.projects:
            return "A project folder"
        for part in p.split("/"):
            if why := name_reason(part):
                return why
        return None


def open_files():
    """Every path this user's processes have open (including working folders)."""
    out = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-w", "-Fn"],
        capture_output=True,
        timeout=30,
        check=True,
        env={"LC_ALL": "en_US.UTF-8"},
    ).stdout
    names = [
        report.display(line[1:])
        for line in out.decode("utf-8", "replace").split("\n")
        if line.startswith("n/")
    ]
    if not names:
        raise OSError("lsof listed nothing")
    return names


def move_to_trash(path):
    done = subprocess.run(
        [TRASH, "-s", path], check=False, capture_output=True, timeout=600
    )
    if done.returncode:
        raise OSError(done.stderr.decode("utf-8", "replace").strip() or "macOS refused")


def inspect(path, device):
    """Fresh facts about an item: identity, size, newest change, and why not to move it."""
    top = os.lstat(path)
    facts = {
        "identity": (top.st_dev, top.st_ino),
        "bytes": 0,
        "newest": top.st_mtime,
        "opened": 0,
        "problem": None,
    }
    if stat.S_ISLNK(top.st_mode) or os.path.realpath(path) != path:
        facts["problem"] = "Reached through a link"
        return facts
    if top.st_dev != device:
        facts["problem"] = "On another disk"
        return facts
    stack, seen = [(path, top)], set()
    while stack:
        full, st = stack.pop()
        facts["newest"] = max(facts["newest"], st.st_mtime)
        if st.st_nlink < 2 or stat.S_ISDIR(st.st_mode) or st.st_ino not in seen:
            seen.add(st.st_ino)
            facts["bytes"] += st.st_blocks * 512
        if not stat.S_ISDIR(st.st_mode):
            if stat.S_ISREG(st.st_mode):
                facts["opened"] = max(facts["opened"], st.st_atime)
            continue
        try:
            if st.st_dev != device:
                raise OSError("another disk inside")
            with os.scandir(full) as entries:
                for e in entries:
                    if why := name_reason(e.name):
                        facts["problem"] = f"{why}: {e.path[len(path) + 1 :]}"
                    stack.append((e.path, e.stat(follow_symlinks=False)))
        except OSError:
            facts["problem"] = facts["problem"] or "Part of it cannot be checked"
    return facts


class Bin:
    def __init__(
        self, guard, data_dir, open_files=open_files, mover=move_to_trash, recent=RECENT
    ):
        self.guard, self.data_dir = guard, data_dir
        self.open_files, self.mover, self.recent = open_files, mover, recent
        self.pending = {}
        self.lock = threading.Lock()

    def _open(self):
        try:
            return self.open_files()
        except (OSError, subprocess.SubprocessError):
            return None

    def _check(self, path, device, opened):
        """(facts, reason it is blocked or None) for the path as the disk has it now."""
        shown = report.display(path)
        why = self.guard.reason(shown)
        if why:
            return None, why
        try:
            facts = inspect(path, device)
        except OSError:
            return None, "No longer there, scan again"
        if facts["problem"]:
            return facts, facts["problem"]
        if opened is None:
            return facts, "Could not check whether it is in use"
        if any(_inside(_key(f), _key(shown)) for f in opened):
            return facts, "A program has it in use"
        if time.time() - facts["newest"] < self.recent:
            return (
                facts,
                "Changed in the last 10 minutes, something may be writing to it",
            )
        return facts, None

    def preview(self, tree, items):
        if not tree or not isinstance(items, list) or not 0 < len(items) <= 500:
            raise ValueError("nothing selected")
        chosen = {}
        for item in items:
            path = tree.item_path(item)
            chosen[path] = (item["id"], item.get("file"))
        for path in sorted(
            chosen, key=len
        ):  # a selected folder already covers what is in it
            if any(path != other and _inside(path, other) for other in chosen):
                del chosen[path]
        device = os.lstat(tree.root).st_dev
        opened = self._open()
        groups = report.group_list(tree, self.guard.home)
        rows, ready = [], []
        for path, (i, name) in chosen.items():
            facts, blocked = self._check(path, device, opened)
            rows.append(
                {
                    "path": report.display(path),
                    "what": WHAT.get(groups[i], UNKNOWN),
                    "bytes": facts["bytes"] if facts else 0,
                    "changed": facts["newest"] if facts else None,
                    "blocked": blocked,
                }
            )
            if not blocked:
                ready.append((path, i, name, facts["identity"]))
        confirm = secrets.token_urlsafe(24) if ready else None
        if confirm:
            with self.lock:
                self.pending = {
                    k: v for k, v in self.pending.items() if v[0] > time.monotonic()
                }
                self.pending[confirm] = (time.monotonic() + CONFIRM_LIFE, tree, ready)
        return {
            "confirm": confirm,
            "items": rows,
            "total": sum(r["bytes"] for r in rows if not r["blocked"]),
        }

    def move(self, tree, confirm):
        with self.lock:  # one move at a time, and a confirm id is spent on first use
            expires, seen, ready = self.pending.pop(
                confirm if isinstance(confirm, str) else "", (0, None, [])
            )
            if seen is not tree or expires < time.monotonic():
                raise ValueError("confirm again")
            results = []
            for path, i, name, identity in ready:
                results.append(self._move_one(tree, path, i, name, identity))
            return {"results": results}

    def _move_one(self, tree, path, i, name, identity):
        shown = report.display(path)
        facts, error = self._check(path, identity[0], self._open())
        if not error and facts["identity"] != identity:
            error = "It changed since you confirmed, nothing moved"
        size = facts["bytes"] if facts else 0
        if not error:
            self._log(shown, size, "moving")
            try:
                self.mover(shown)
                if os.path.lexists(path):
                    error = "macOS did not move it"
            except (OSError, subprocess.SubprocessError) as e:
                error = str(e)
        self._log(shown, size, error or "moved to Trash")
        if not error:
            tree.remove(i, name)
        return {"path": shown, "bytes": size, "ok": not error, "error": error}

    def _log(self, path, size, result):
        os.makedirs(self.data_dir, mode=0o700, exist_ok=True)
        fd = os.open(
            os.path.join(self.data_dir, "trash.log"),
            os.O_WRONLY | os.O_CREAT | os.O_APPEND,
            0o600,
        )
        with os.fdopen(fd, "a") as f:
            f.write(
                json.dumps(
                    {
                        "time": f"{datetime.now():%F %T}",
                        "path": path,
                        "bytes": size,
                        "result": result,
                    }
                )
                + "\n"
            )

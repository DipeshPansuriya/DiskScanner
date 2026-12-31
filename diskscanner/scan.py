"""Read-only folder scanner. Allocated size, hard links once, one volume, no symlinks."""

import multiprocessing
import os
import stat
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

BIG = 100_000_000  # files at least this large are listed by name
CARGO, DOTNET = 1, 2  # folder flags used to recognise build output
_DATALESS = 0x40000000  # cloud-only folder: listing it would download it

_counters = None  # (files, bytes) shared with worker processes


class Tree:
    """Folders in parallel lists; a parent always comes before its children."""

    def __init__(self, root):
        self.root = root
        self.names, self.parents, self.own, self.count, self.flags = [], [], [], [], []
        self.big = []  # (folder id, file name, bytes)
        self.denied = []  # folders that could not be read
        self._links = set()
        self.gone = set()  # folder ids moved to Trash since the scan

    def add(self, parent, name):
        self.names.append(name)
        self.parents.append(parent)
        self.own.append(0)
        self.count.append(0)
        self.flags.append(0)
        return len(self.names) - 1

    def fill(self, i, rec):
        own, count, flags, big, links, denied = rec
        for key, size, name in links:
            if key not in self._links:
                self._links.add(key)
                own += size
                count += 1
                if name:
                    self.big.append((i, name, size))
        self.own[i], self.count[i], self.flags[i] = own, count, flags
        self.big += [(i, n, s) for n, s in big]
        if denied:
            self.denied.append(self.path(i))

    def finish(self):
        self.total, self.files = self.own[:], self.count[:]
        self.kids = [[] for _ in self.names]
        for i in range(len(self.names) - 1, 0, -1):
            p = self.parents[i]
            self.total[p] += self.total[i]
            self.files[p] += self.files[i]
            self.kids[p].append(i)
        self._links = set()
        return self

    def path(self, i):
        parts = []
        while i > 0:
            parts.append(self.names[i])
            i = self.parents[i]
        return os.path.join(self.root, *reversed(parts))

    def paths(self):
        out = [self.root]
        for i in range(1, len(self.names)):
            out.append(os.path.join(out[self.parents[i]], self.names[i]))
        return out

    def item_path(self, item):
        """Path of something the scan found: a folder id, or a listed large file in it."""
        i = item.get("id") if isinstance(item, dict) else None
        if type(i) is not int or not 0 <= i < len(self.names) or i in self.gone:
            raise ValueError("unknown item")
        name = item.get("file")
        if name is None:
            return self.path(i)
        if not any(d == i and n == name for d, n, _ in self.big):
            raise ValueError("unknown item")
        return os.path.join(self.path(i), name)

    def remove(self, i, name=None):
        """Take a folder, or one large file in folder `i`, out of the totals."""
        if name is None:
            size, count, at = self.total[i], self.files[i], self.parents[i]
            self.kids[at].remove(i)
            stack = [i]
            while stack:
                k = stack.pop()
                stack += self.kids[k]
                self.kids[k] = []
                self.own[k] = self.total[k] = self.files[k] = 0
                self.gone.add(k)
            self.big = [b for b in self.big if b[0] not in self.gone]
            gone_path = self.path(i)
            self.denied = [
                d
                for d in self.denied
                if d != gone_path and not d.startswith(gone_path + "/")
            ]
        else:
            size = next(s for d, n, s in self.big if d == i and n == name)
            count, at = 1, i
            self.big = [b for b in self.big if b[:2] != (i, name)]
            self.own[i] -= size
        while at >= 0:
            self.total[at] -= size
            self.files[at] -= count
            at = self.parents[at]

    def find(self, path):
        rel = os.path.relpath(path, self.root)
        i = 0
        for part in [] if rel == "." else rel.split(os.sep):
            i = next((k for k in self.kids[i] if self.names[k] == part), None)
            if i is None:
                return None
        return i


def _list(path, dev, big):
    """One folder -> (record, child folder names)."""
    own = count = flags = 0
    found, links, subdirs = [], [], []
    denied = False
    try:
        with os.scandir(path) as entries:
            for e in entries:
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                name = e.name
                size = st.st_blocks * 512
                if stat.S_ISDIR(st.st_mode):
                    if st.st_dev != dev or st.st_flags & _DATALESS:
                        continue
                    own += size
                    subdirs.append(name)
                    continue
                if name in ("Cargo.toml", "CACHEDIR.TAG"):
                    flags |= CARGO
                elif name.endswith((".csproj", ".fsproj", ".vbproj")):
                    flags |= DOTNET
                if st.st_nlink > 1:
                    links.append((st.st_ino, size, name if size >= big else None))
                    continue
                own += size
                count += 1
                if size >= big:
                    found.append((name, size))
    except OSError:
        denied = True
    return (own, count, flags, found, links, denied), subdirs


def _init(files, size):
    global _counters
    _counters = (files, size)
    os.nice(10)


def _report(files, size):
    for value, n in zip(_counters, (files, size)):
        with value.get_lock():
            value.value += n


def _walk(path, dev, big):
    """A whole subtree, as (local parent index, name, record) rows."""
    rows = []
    stack = [(-1, "", path)]
    files = size = 0
    while stack:
        parent, name, full = stack.pop()
        rec, subdirs = _list(full, dev, big)
        me = len(rows)
        rows.append((parent, name, rec))
        stack += [(me, n, full + "/" + n) for n in subdirs]
        files += rec[1]
        size += rec[0]
        if _counters and files >= 2000:
            _report(files, size)
            files = size = 0
    if _counters:
        _report(files, size)
    return rows


def _graft(tree, at, rows):
    ids = [at]
    tree.fill(at, rows[0][2])
    for parent, name, rec in rows[1:]:
        i = tree.add(ids[parent], name)
        ids.append(i)
        tree.fill(i, rec)


def scan(root, workers=1, units=600, big=BIG, progress=None):
    dev = os.lstat(root).st_dev
    tree = Tree(root)
    tree.add(-1, root)
    if workers <= 1:
        _graft(tree, 0, _walk(root, dev, big))
    else:
        # Read the top levels here until there are enough subtrees to share out.
        queue, head = [(0, root)], 0
        while head < len(queue) and len(queue) - head < units:
            i, path = queue[head]
            head += 1
            rec, subdirs = _list(path, dev, big)
            tree.fill(i, rec)
            queue += [(tree.add(i, n), os.path.join(path, n)) for n in subdirs]
        ctx = multiprocessing.get_context("spawn")
        files, size = ctx.Value("q", sum(tree.count)), ctx.Value("q", sum(tree.own))
        with ProcessPoolExecutor(
            workers, mp_context=ctx, initializer=_init, initargs=(files, size)
        ) as pool:
            jobs = [(i, pool.submit(_walk, path, dev, big)) for i, path in queue[head:]]
            waiting = {f for _, f in jobs}
            while waiting:
                _, waiting = wait(waiting, timeout=0.3, return_when=FIRST_COMPLETED)
                if progress:
                    progress({"files": files.value, "bytes": size.value})
            for i, job in jobs:
                _graft(tree, i, job.result())
    tree.finish()
    if progress:
        progress({"files": tree.files[0], "bytes": tree.total[0]})
    return tree

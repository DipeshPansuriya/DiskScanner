import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest

from diskscanner import scan, trash


def write(path, size=10):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size))


def age(path, seconds=3600):
    then = time.time() - seconds
    for d, dirs, files in os.walk(path, topdown=False):
        for n in files + dirs:
            os.utime(os.path.join(d, n), (then, then), follow_symlinks=False)
    os.utime(path, (then, then))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.home = f"{self.tmp}/home"
        self.own = f"{self.home}/Desktop/Work/Project/DiskScanner"
        self.guard = trash.Guard(
            self.home,
            hubs=[f"{self.home}/Desktop/Work/agent-hub"],
            own=self.own,
            tmp=f"{self.tmp}/T",
        )
        for d in (self.home, f"{self.tmp}/T", self.own):
            os.makedirs(d, exist_ok=True)

    def h(self, rel):
        return f"{self.home}/{rel}"


class GuardTest(Base):
    def test_system_places_refused(self):
        for p in (
            "/",
            "/System",
            "/System/Library/x",
            "/Library",
            "/Library/Logs",
            "/usr/local/x",
            "/bin/ls",
            "/sbin",
            "/private",
            "/private/var",
            "/private/var/db/x",
            "/private/etc/x",
            "/private/tmp",
            "/opt",
            "/Applications",
            "/Users",
            "/Users/other/file",
            "/cores",
            "/Volumes/x",
        ):
            self.assertTrue(self.guard.reason(p), p)

    def test_personal_places_refused(self):
        for rel in (
            "",
            "Library",
            "Library/Caches",
            "Library/Application Support",
            "Desktop",
            "Documents",
            "Downloads",
            ".ssh",
            ".ssh/id",
            ".claude",
            ".claude/x/y",
            ".agents",
            ".Trash/x",
            "Library/Keychains/login",
            "a/Keychains",
            "p/.env",
            "p/.env.prod",
            "p/prod.env",
            "p/.git",
            "p/.git/objects",
            "Desktop/Work",
            "Desktop/Work/Project",
            "Desktop/Work/Project/CodeConverter",
            "Desktop/Work/LocalAI-Cache",
            "Desktop/Work/agent-hub",
            "Desktop/Work/agent-hub/docs",
            "Desktop/Work/Project/DiskScanner/data",
        ):
            self.assertTrue(self.guard.reason(self.h(rel).rstrip("/")), rel)

    def test_case_does_not_bypass(self):
        self.assertTrue(self.guard.reason(self.h("library/caches")))
        self.assertTrue(self.guard.reason("/system/x"))

    def test_ancestors_refused(self):
        for p in (self.tmp, os.path.dirname(self.tmp), f"{self.tmp}/T"):
            self.assertTrue(self.guard.reason(p), p)

    def test_ordinary_items_allowed(self):
        for p in (
            self.h("Desktop/Work/Project/CodeConverter/target"),
            self.h("Downloads/a.iso"),
            self.h("Library/Caches/thing"),
            self.h(".cache/uv"),
            f"{self.tmp}/T/build",
            "/Applications/Some.app",
            "/opt/homebrew",
            "/private/tmp/x",
        ):
            self.assertIsNone(self.guard.reason(p), p)


class ProjectRootTest(Base):
    def guard_at(self, own, projects=()):
        return trash.Guard(
            self.home, hubs=[], own=self.h(own), tmp=f"{self.tmp}/T", projects=projects
        )

    def test_folders_that_hold_this_app_are_project_roots(self):
        g = self.guard_at("Desktop/me/code/DiskScanner")
        for rel in (
            "Desktop/me",
            "Desktop/me/code",
            "Desktop/me/cache",
            "Desktop/me/code/app",
        ):
            self.assertTrue(g.reason(self.h(rel)), rel)
        self.assertIsNone(g.reason(self.h("Desktop/me/code/app/target")))

    def test_home_and_standard_folders_are_never_project_roots(self):
        for own in ("Downloads/DiskScanner", "DiskScanner"):
            g = self.guard_at(own)
            for rel in ("Downloads/a.iso", "Desktop/old", ".cache"):
                self.assertIsNone(g.reason(self.h(rel)), f"{own}: {rel}")

    def test_projects_setting_adds_roots(self):
        g = self.guard_at("DiskScanner", projects=[self.h("Projects")])
        for rel in ("Projects", "projects/app"):
            self.assertTrue(g.reason(self.h(rel)), rel)
        self.assertIsNone(g.reason(self.h("Projects/app/target")))


class MoveTest(Base):
    def setUp(self):
        super().setUp()
        for name in ("one", "two"):
            write(self.h(f"work/{name}/f"), 200_000)
        age(self.h("work"))
        self.open = []
        self.moved = []
        self.data = f"{self.tmp}/data"

    def mover(self, path):
        self.moved.append(path)
        os.rename(path, f"{self.tmp}/T/{len(self.moved)}")

    def make(self, **kw):
        kw.setdefault("open_files", lambda: self.open)
        kw.setdefault("mover", self.mover)
        self.tree = scan.scan(self.home)
        return trash.Bin(self.guard, self.data, **kw)

    def item(self, rel):
        return {"id": self.tree.find(self.h(rel))}

    def preview(self, b, *rels):
        return b.preview(self.tree, [self.item(r) for r in rels])

    def test_preview_then_move_updates_tree_and_log(self):
        b = self.make()
        before = self.tree.total[0]
        p = self.preview(b, "work/one")
        row = p["items"][0]
        self.assertIsNone(row["blocked"])
        self.assertEqual(row["path"], self.h("work/one"))
        self.assertGreater(row["bytes"], 199_000)
        self.assertIn("Unknown", row["what"])
        self.assertEqual(self.moved, [])
        done = b.move(self.tree, p["confirm"])
        self.assertTrue(done["results"][0]["ok"])
        self.assertEqual(self.moved, [self.h("work/one")])
        self.assertIsNone(self.tree.find(self.h("work/one")))
        self.assertEqual(self.tree.total[0], before - row["bytes"])
        self.assertEqual(stat.S_IMODE(os.stat(f"{self.data}/trash.log").st_mode), 0o600)
        with open(f"{self.data}/trash.log") as f:
            self.assertEqual(json.loads(f.readline())["path"], self.h("work/one"))

    def test_confirm_id_works_once_and_must_exist(self):
        b = self.make()
        p = self.preview(b, "work/one")
        b.move(self.tree, p["confirm"])
        for bad in (p["confirm"], "nope", None):
            with self.assertRaises(ValueError):
                b.move(self.tree, bad)

    def test_confirm_id_dies_with_a_new_scan(self):
        b = self.make()
        p = self.preview(b, "work/one")
        with self.assertRaises(ValueError):
            b.move(scan.scan(self.home), p["confirm"])

    def test_item_not_in_scan(self):
        b = self.make()
        for bad in (
            {"id": 10**9},
            {"id": "1"},
            {"id": 0, "file": "nope"},
            {"path": "/etc"},
            {},
        ):
            with self.assertRaises(ValueError):
                b.preview(self.tree, [bad])
        with self.assertRaises(ValueError):
            b.preview(self.tree, [])

    def test_protected_name_inside_folder_blocks_it(self):
        for name in (".env", ".git/HEAD"):
            write(self.h(f"work/one/deep/{name}"))
            age(self.h("work"))
            b = self.make()
            p = self.preview(b, "work/one")
            self.assertIn(name.split("/")[0], p["items"][0]["blocked"])
            self.assertIsNone(p["confirm"])
            shutil.rmtree(self.h("work/one/deep"))

    def test_symlink_rejected(self):
        b = self.make()
        ids = [self.item("work/one")]
        os.rename(self.h("work/one"), self.h("real"))
        os.symlink(self.h("real"), self.h("work/one"))
        p = b.preview(self.tree, ids)
        self.assertIn("link", p["items"][0]["blocked"])

    def test_symlinked_parent_rejected(self):
        b = self.make()
        ids = [self.item("work/one")]
        os.rename(self.h("work"), self.h("real"))
        os.symlink(self.h("real"), self.h("work"))
        self.assertIn("link", b.preview(self.tree, ids)["items"][0]["blocked"])

    def test_swapped_inode_rejected_at_move(self):
        b = self.make()
        p = self.preview(b, "work/one")
        os.rename(self.h("work/one"), self.h("kept"))
        shutil.copytree(self.h("kept"), self.h("work/one"))
        result = b.move(self.tree, p["confirm"])["results"][0]
        self.assertFalse(result["ok"])
        self.assertIn("changed", result["error"])
        self.assertEqual(self.moved, [])

    def test_open_files_block(self):
        b = self.make()
        self.open = [self.h("work/one/f")]
        self.assertIn("in use", self.preview(b, "work/one")["items"][0]["blocked"])
        self.assertIsNone(self.preview(b, "work/two")["items"][0]["blocked"])

    def test_opened_between_preview_and_move(self):
        b = self.make()
        p = self.preview(b, "work/one")
        self.open = [self.h("work/one/f")]
        self.assertFalse(b.move(self.tree, p["confirm"])["results"][0]["ok"])
        self.assertEqual(self.moved, [])

    def test_failed_open_check_refuses(self):
        def broken():
            raise subprocess.TimeoutExpired("lsof", 1)

        b = self.make(open_files=broken)
        p = self.preview(b, "work/one")
        self.assertIn("check", p["items"][0]["blocked"])
        self.assertIsNone(p["confirm"])

    def test_recently_changed_blocks(self):
        write(self.h("work/one/new"))
        b = self.make()
        self.assertIn("10 minutes", self.preview(b, "work/one")["items"][0]["blocked"])

    def test_partial_failure_reported(self):
        def mover(path):
            if path.endswith("two"):
                raise OSError("disk says no")
            self.mover(path)

        b = self.make(mover=mover)
        p = self.preview(b, "work/one", "work/two")
        results = {r["path"]: r for r in b.move(self.tree, p["confirm"])["results"]}
        self.assertTrue(results[self.h("work/one")]["ok"])
        self.assertIn("disk says no", results[self.h("work/two")]["error"])
        self.assertIsNotNone(self.tree.find(self.h("work/two")))

    def test_mover_that_leaves_item_counts_as_failure(self):
        b = self.make(mover=lambda path: None)
        p = self.preview(b, "work/one")
        self.assertFalse(b.move(self.tree, p["confirm"])["results"][0]["ok"])

    def test_child_of_selected_folder_is_not_counted_twice(self):
        b = self.make()
        p = self.preview(b, "work/one", "work")
        self.assertEqual([r["path"] for r in p["items"]], [self.h("work")])

    def test_big_file(self):
        write(self.h("work/big"), 1_000_000)
        age(self.h("work"))
        self.tree = scan.scan(self.home, big=500_000)
        b = trash.Bin(self.guard, self.data, open_files=list, mover=self.mover)
        p = b.preview(
            self.tree, [{"id": self.tree.find(self.h("work")), "file": "big"}]
        )
        self.assertTrue(b.move(self.tree, p["confirm"])["results"][0]["ok"])
        self.assertEqual(self.tree.big, [])


class OpenFilesTest(Base):
    def test_sees_a_file_this_process_holds(self):
        write(self.h("held"))
        with open(self.h("held")):
            self.assertIn(self.h("held"), trash.open_files())


if __name__ == "__main__":
    unittest.main()

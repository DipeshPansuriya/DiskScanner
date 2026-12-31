import os
import unittest

from diskscanner import scan, suggest

from .test_trash import Base, write

MIN = 40_000


class SuggestTest(Base):
    def make(self, rel, size=60_000):
        write(self.h(rel), size)

    def run_it(self, snapshot=None, opened=(), minimum=MIN):
        tree = scan.scan(self.tmp, big=MIN)
        opened = None if opened is None else list(opened)
        return tree, suggest.suggestions(
            tree,
            self.home,
            f"{self.tmp}/T",
            self.guard,
            opened,
            snapshot=snapshot,
            minimum=minimum,
        )

    def places(self, out, level):
        return [row["where"] for row in out[level]["rows"]]

    def everything(self, out):
        return self.places(out, "safe") + self.places(out, "check")

    def test_rules_match_and_are_largest_first(self):
        self.make(".cache/uv/archive-v0/x/f", 60_000)
        self.make(".npm/_cacache/f", 200_000)
        self.make(".local/share/hub-dropped/old/f")
        _, out = self.run_it()
        self.assertEqual(
            self.places(out, "safe"), ["~/.npm/_cacache", "~/.cache/uv/archive-v0"]
        )
        self.assertEqual(self.places(out, "check"), ["~/.local/share/hub-dropped"])
        self.assertEqual(
            out["safe"]["total"], sum(r["bytes"] for r in out["safe"]["rows"])
        )
        row = out["safe"]["rows"][0]
        for key in ("name", "why", "effect", "changed", "opened", "items"):
            self.assertTrue(row[key], key)

    def test_build_output_needs_its_project_file(self):
        base = "Desktop/Work/Project/app"
        self.make(f"{base}/node_modules/a/f")
        self.make(f"{base}/target/f")
        self.make(f"{base}/bin/f")
        _, out = self.run_it()
        self.assertEqual(self.everything(out), [])
        for name in ("package.json", "package-lock.json", "Cargo.toml", "app.csproj"):
            self.make(f"{base}/{name}", 10)
        _, out = self.run_it()
        self.assertEqual(
            sorted(self.places(out, "safe")), [f"~/{base}/bin", f"~/{base}/target"]
        )
        self.assertEqual(self.places(out, "check"), [f"~/{base}/node_modules"])

    def test_installed_packages_are_always_check_first(self):
        self.make("p/a/node_modules/f")
        self.make("p/a/package.json", 10)
        self.make("p/b/.venv/f")
        self.make("p/b/uv.lock", 10)
        _, out = self.run_it()
        self.assertEqual(
            sorted(self.places(out, "check")), ["~/p/a/node_modules", "~/p/b/.venv"]
        )
        self.assertEqual(self.places(out, "safe"), [])

    def test_no_build_output_inside_apps_library_or_hidden_folders(self):
        for base in (".tool/a", "Library/Application Support/x", "Thing.app/Contents"):
            self.make(f"{base}/node_modules/f")
            self.make(f"{base}/package.json", 10)
        _, out = self.run_it()
        self.assertEqual(self.everything(out), [])

    def test_refused_items_are_never_offered(self):
        self.make(".cache/uv/archive-v0/f")
        self.make(".cache/uv/archive-v0/deep/.env", 10)
        self.make(".npm/_cacache/r/.git/f")
        self.make(".claude/x/node_modules/f")
        _, out = self.run_it()
        self.assertEqual(self.everything(out), [])

    def test_refused_folder_offers_its_movable_subfolders(self):
        self.make(".local/share/hub-dropped/clean/f")
        self.make(".local/share/hub-dropped/dirty/f")
        self.make(".local/share/hub-dropped/dirty/.env", 10)
        _, out = self.run_it()
        self.assertEqual(
            self.places(out, "check"), ["~/.local/share/hub-dropped/clean"]
        )

    def test_nothing_is_counted_twice(self):
        self.make(".local/share/hub-dropped/one/f")
        self.make("p/a/node_modules/b/node_modules/f")
        self.make("p/a/node_modules/b/package.json", 10)
        self.make("p/a/package.json", 10)
        _, out = self.run_it()
        self.assertEqual(
            sorted(self.everything(out)),
            ["~/.local/share/hub-dropped", "~/p/a/node_modules"],
        )

    def test_small_items_are_skipped(self):
        self.make(".npm/_cacache/f", 60_000)
        _, out = self.run_it(minimum=1_000_000)
        self.assertEqual(self.everything(out), [])
        self.assertEqual(suggest.MINIMUM, 100_000_000)

    def test_unknown_folder_is_never_safe_and_only_listed_when_it_grew(self):
        self.make("mystery/f", 200_000)
        _tree, out = self.run_it()
        self.assertEqual((self.everything(out), out["look"]), ([], []))
        old = {"dirs": {self.tmp: 0}}
        _, out = self.run_it(snapshot=old)
        self.assertEqual(self.everything(out), [])
        self.assertEqual([r["where"] for r in out["look"]], ["~/mystery"])
        self.assertNotIn("level", out["look"][0])

    def test_temporary_copies_are_information_only(self):
        write(f"{self.tmp}/T/build-1/target/f", 60_000)
        write(f"{self.tmp}/T/build-2/f", 60_000)
        write(f"{self.tmp}/T/build-1/Cargo.toml", 10)
        _, out = self.run_it(opened=[f"{self.tmp}/T/build-1/target/f"])
        self.assertEqual(self.everything(out), [])
        temp = {os.path.basename(r["path"]): r["in_use"] for r in out["temp"]}
        self.assertEqual(temp, {"build-1": True, "build-2": False})

    def test_each_model_counts_only_its_own_shared_blobs(self):
        hub = ".cache/huggingface/hub"
        for name, size in (
            ("aa/mine", 80_000),
            ("bb/both", 70_000),
            ("cc/other", 90_000),
        ):
            self.make(f"{hub}/blobs/{name}", size)
        for model, blobs in (
            ("models--org--one", ["aa/mine", "bb/both"]),
            ("models--org--two", ["bb/both", "cc/other"]),
        ):
            os.makedirs(self.h(f"{hub}/{model}/blobs"))
            for blob in blobs:
                os.symlink(
                    f"../../blobs/{blob}",
                    self.h(f"{hub}/{model}/blobs/{os.path.basename(blob)}"),
                )
        tree, out = self.run_it()
        rows = {r["name"]: r for r in out["check"]["rows"]}
        self.assertEqual(sorted(rows), ["AI model org/one", "AI model org/two"])
        self.assertEqual(
            [i["file"] for i in rows["AI model org/one"]["items"]], [None, "mine"]
        )
        for row in rows.values():
            for item in row["items"]:
                self.assertEqual(tree.item_path(item), item["path"])
                self.assertNotEqual(item["file"], "both")

    def test_moved_items_drop_out(self):
        self.make(".npm/_cacache/f", 60_000)
        self.make(".cache/uv/archive-v0/f", 60_000)
        tree, out = self.run_it()
        tree.remove(out["safe"]["rows"][0]["items"][0]["id"])
        left = suggest.current(out, tree)
        self.assertEqual(len(left["safe"]["rows"]), 1)
        self.assertEqual(left["safe"]["total"], left["safe"]["rows"][0]["bytes"])


if __name__ == "__main__":
    unittest.main()

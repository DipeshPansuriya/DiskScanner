import os
import shutil
import stat
import tempfile
import unittest

from diskscanner import report, scan


def write(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size))


def alloc(path):
    return os.lstat(path).st_blocks * 512


def node(tree, rel):
    return tree.find(os.path.join(tree.root, rel))


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.root = os.path.join(self.tmp, "vol")
        os.mkdir(self.root)
        self.addCleanup(self.remove)

    def remove(self):
        for d, dirs, _ in os.walk(self.tmp):
            for x in dirs:
                p = os.path.join(d, x)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        shutil.rmtree(self.tmp)

    def p(self, rel):
        return os.path.join(self.root, rel)


class ScanTest(Fixture):
    def test_sizes_roll_up(self):
        write(self.p("a/b/one"), 300_000)
        write(self.p("a/two"), 100_000)
        t = scan.scan(self.root)
        one, two = alloc(self.p("a/b/one")), alloc(self.p("a/two"))
        self.assertEqual(t.total[node(t, "a/b")], one)
        self.assertEqual(t.total[node(t, "a")], one + two)
        self.assertEqual(t.total[0], one + two)
        self.assertEqual(t.files[0], 2)

    def test_hard_links_counted_once(self):
        write(self.p("a/f"), 500_000)
        os.mkdir(self.p("b"))
        os.link(self.p("a/f"), self.p("b/g"))
        t = scan.scan(self.root)
        self.assertEqual(t.total[0], alloc(self.p("a/f")))
        self.assertEqual(t.total[node(t, "a")] + t.total[node(t, "b")], t.total[0])

    def test_symlinks_not_followed(self):
        write(os.path.join(self.tmp, "outside/big"), 900_000)
        os.symlink(os.path.join(self.tmp, "outside"), self.p("link"))
        t = scan.scan(self.root)
        self.assertLess(t.total[0], 100_000)
        self.assertIsNone(node(t, "link"))

    def test_sparse_file_uses_allocated_size(self):
        with open(self.p("sparse"), "wb") as f:
            f.truncate(50_000_000)
        t = scan.scan(self.root)
        self.assertEqual(t.total[0], alloc(self.p("sparse")))
        self.assertLess(t.total[0], 1_000_000)

    def test_unreadable_folder_listed(self):
        write(self.p("locked/f"), 1000)
        os.chmod(self.p("locked"), 0)
        t = scan.scan(self.root)
        self.assertEqual(t.denied, [self.p("locked")])

    def test_big_files_listed(self):
        write(self.p("a/big"), 2_000_000)
        write(self.p("a/small"), 1000)
        t = scan.scan(self.root, big=1_000_000)
        self.assertEqual([(t.path(d), n) for d, n, _ in t.big], [(self.p("a"), "big")])

    def test_parallel_matches_single(self):
        for i in range(6):
            write(self.p(f"d{i}/x/y/z/f"), 10_000 * (i + 1))
        write(self.p("d0/shared"), 200_000)
        os.link(self.p("d0/shared"), self.p("d5/x/shared"))
        seen = []
        a = scan.scan(self.root)
        b = scan.scan(self.root, workers=3, units=4, progress=seen.append)
        self.assertEqual(a.total[0], b.total[0])
        self.assertEqual(a.files[0], b.files[0])
        self.assertEqual(len(a.names), len(b.names))
        self.assertEqual(seen[-1]["files"], 7)


class ReportTest(Fixture):
    def test_groups_count_each_byte_once(self):
        home = self.p("Users/u")
        write(f"{home}/.cache/huggingface/m", 400_000)
        write(f"{home}/Library/Application Support/x/data", 100_000)
        write(f"{home}/Library/Application Support/x/node_modules/n", 200_000)
        write(f"{home}/proj/Cargo.toml", 10)
        write(f"{home}/proj/target/debug/bin", 300_000)
        write(f"{home}/other/target/keep", 50_000)
        t = scan.scan(self.root)
        g = {x["name"]: x for x in report.groups(t, home=home)}
        self.assertEqual(g["AI models"]["bytes"], alloc(f"{home}/.cache/huggingface/m"))
        self.assertEqual(
            g["Build output"]["bytes"],
            alloc(f"{home}/proj/target/debug/bin")
            + alloc(f"{home}/Library/Application Support/x/node_modules/n"),
        )
        self.assertEqual(
            g["App data"]["bytes"], alloc(f"{home}/Library/Application Support/x/data")
        )
        self.assertEqual(sum(x["bytes"] for x in g.values()), t.total[0])

    def test_growth_diff(self):
        data = os.path.join(self.tmp, "data")
        write(self.p("a/f"), 200_000)
        write(self.p("gone/f"), 200_000)
        old = report.save_snapshot(scan.scan(self.root), data, minimum=100_000)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(data, old)).st_mode), 0o600)
        write(self.p("a/g"), 3_000_000)
        os.remove(self.p("gone/f"))
        now = scan.scan(self.root)
        rows = {
            r["path"]: r
            for r in report.diff(now, report.load_snapshot(data, old), minimum=100_000)
        }
        self.assertEqual(rows[self.p("a")]["change"], alloc(self.p("a/g")))
        self.assertLess(rows[self.p("gone")]["change"], 0)

    def test_keeps_last_30_and_touches_nothing_else(self):
        data = os.path.join(self.tmp, "data")
        write(os.path.join(data, "notes.txt"), 10)
        t = scan.scan(self.root)
        for _ in range(33):
            report.save_snapshot(t, data)
        self.assertEqual(len(report.list_snapshots(data)), 30)
        self.assertTrue(os.path.exists(os.path.join(data, "notes.txt")))

    def test_bad_snapshot_name_rejected(self):
        with self.assertRaises(ValueError):
            report.load_snapshot(self.tmp, "../x")


if __name__ == "__main__":
    unittest.main()

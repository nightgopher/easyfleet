"""Real CLI integration, using only a private synthetic project."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "deploy"))
from layerfs_review import review


class ReviewTests(unittest.TestCase):
    def test_rejects_bad_references_before_store_access(self):
        ref = "ef-" + "a"*32 + "@" + "b"*66
        for refs in ([], [ref, ref], ["main"], [ref + " --force"], [ref[:-1]]):
            with self.assertRaises(ValueError):
                review("p", refs)

    @unittest.skipUnless(os.environ.get("FLEET_TEST_LAYERFS_BIN"), "requires LayerFS")
    def test_review_private_branch_and_conflict(self):
        binary = os.environ["FLEET_TEST_LAYERFS_BIN"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / "src"
            src.mkdir()
            (src / "f").write_text("original")
            store = root / "store"
            store.mkdir()
            project = "fleet/demo"
            config = root / "config"
            config.write_text(json.dumps(dict(binary=binary, root=str(store),
                                              projects={"p": dict(project=project, path=str(src))})))

            def run(*args, content=None):
                out = subprocess.check_output([binary, *args, "--json"], input=content,
                                              env=dict(PATH="/bin:/usr/bin", HOME=str(root),
                                                       LAYERFS_ROOT=str(store), LAYERFS_CALLER="easyfleet"))
                return json.loads(out)

            run("home", "init")
            run("store", "create", "fleet")
            run("project", "init", project, str(src))
            def main_head():
                return run("branch", "get", project, "main")["commit"]

            base = main_head()
            def source(letter, path):
                branch = "ef-" + letter*32
                run("branch", "fork", project, branch, "main")
                head = run("file", "write", project, branch, path, content=letter.encode())["commit"]
                return branch + "@" + head

            a, b, c = source("a", "/f"), source("b", "/b"), source("c", "/f")
            with patch.dict(os.environ, FLEET_LAYERFS_CONFIG=str(config)):
                report = review("p", [a, b])
                self.assertEqual(report["base"], base)
                self.assertEqual({r["path"] for r in report["changes"]}, {"/f", "/b"})
                self.assertIn("--expected " + base, report["publish_after_review"])
                self.assertIn("--at " + report["checkpoint"], report["publish_after_review"])
                with self.assertRaisesRegex(ValueError, "Conflict.*f"):
                    review("p", [a, c])
                with self.assertRaisesRegex(ValueError, "已变化"):
                    review("p", [a.split("@")[0] + "@" + base])
            self.assertEqual(main_head(), base)
            self.assertEqual((src / "f").read_text(), "original")


if __name__ == "__main__":
    unittest.main()

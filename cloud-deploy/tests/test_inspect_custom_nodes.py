import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


INSPECTOR = Path(__file__).resolve().parents[1] / "scripts" / "inspect_custom_nodes.py"


@unittest.skipUnless(shutil.which("git"), "Git is required to inspect repository fixtures")
class InspectCustomNodesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.mirrors = self.base / "local mirrors"
        self.mirrors.mkdir()
        self.env = {
            **os.environ, "GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"url.{self.mirrors.as_uri()}/.insteadOf",
            "GIT_CONFIG_VALUE_0": "https://github.com/test-owner/",
        }

    def repository(self, name, files, *, links=()):
        repo = self.mirrors / f"{name}.git"
        repo.mkdir()

        def git(*args, data=None):
            return subprocess.run(
                ["git", "-c", "core.autocrlf=false", "-c", "user.name=Fixture",
                 "-c", "user.email=fixture@example.invalid", *args], cwd=repo,
                env=self.env, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
            ).stdout.decode("ascii").strip()

        git("init", "-q")
        for path, content in files.items():
            item = repo / path
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_bytes(content.encode("utf-8"))
        git("add", ".")
        for path, destination in links:
            blob = git("hash-object", "-w", "--stdin", data=destination.encode())
            git("update-index", "--add", "--cacheinfo", f"120000,{blob},{path}")
        git("commit", "-qm", "Fixture")
        return git("rev-parse", "HEAD")

    def inspect(self, *names):
        return subprocess.run(
            [sys.executable, "-X", "utf8", "-B", str(INSPECTOR),
             *(f"https://github.com/test-owner/{name}" for name in names)],
            cwd=self.base, env=self.env, capture_output=True, encoding="utf-8", timeout=90,
        )

    def test_reads_in_input_order_at_exact_commit_and_keeps_readme_text(self):
        text = "# 扩展\n\n```bash\npython install.py\n```\n"
        second = self.repository("second", {
            "README.md": text, ".github/README.md": "other", "docs/README.md": "other",
            "requirements.txt": "package==1",
        })
        first = self.repository("first", {"docs/README.md": "Hosted docs\n", "deps/requirements.txt": "nested"},
                                links=[(".github/ReadMe.rst", "../docs/README.md"),
                                       ("requirements.txt", "deps/requirements.txt")])
        result = self.inspect("second.git/", "first")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            {"url": "https://github.com/test-owner/second.git", "revision": second,
             "readme_path": "README.md", "readme": text, "root_requirements": True},
            {"url": "https://github.com/test-owner/first.git", "revision": first,
             "readme_path": ".github/ReadMe.rst", "readme": "Hosted docs\n", "root_requirements": True},
        ])

    def test_distinguishes_missing_empty_and_unreadable_readme(self):
        self.repository("missing", {"src/requirements.txt": "nested"})
        self.repository("empty", {"docs/README.md": "", "requirements.txt/readme": "directory"})
        self.repository("unreadable", {"info.md": "target"}, links=[("README.md", "missing.md")])
        self.repository("outside", {"readme.md": "setup"}, links=[("requirements.txt", "../requirements.txt")])
        result = self.inspect("missing", "empty")
        self.assertEqual(result.returncode, 0, result.stderr)
        missing, empty = json.loads(result.stdout)
        self.assertEqual((missing["readme_path"], missing["readme"], missing["root_requirements"]), (None, None, False))
        self.assertEqual((empty["readme_path"], empty["readme"], empty["root_requirements"]), ("docs/README.md", "", False))

        for failed_repo in ("unreadable", "outside", "unknown-repository"):
            with self.subTest(repo=failed_repo):
                result = self.inspect("missing", failed_repo)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("repository 2", result.stderr)
                self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()

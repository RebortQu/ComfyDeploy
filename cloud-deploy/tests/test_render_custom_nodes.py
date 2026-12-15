import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from test_model_batch import entry, write_manifest


DEPLOY_ROOT = Path(__file__).resolve().parents[1]
with mock.patch.object(sys, "path", [str(DEPLOY_ROOT / "scripts"), *sys.path]):
    from model_batch import BatchError
    from render_custom_nodes import render_install_script


def find_bash():
    bash = shutil.which("bash")
    if bash or os.name != "nt":
        return bash
    git = shutil.which("git")
    if git:
        candidate = Path(git).parent.parent / "bin" / "bash.exe"
        if candidate.is_file():
            return str(candidate)
    return None


BASH = find_bash()


class RenderCustomNodesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.deploy = self.base / "cloud deploy"
        self.artifacts = self.deploy / "artifacts"
        self.model_dir = self.artifacts / "model-info"
        self.model_dir.mkdir(parents=True)

    def test_rejects_invalid_repository_links_and_folder_collisions(self):
        for url in (
            "https://github.com.example.org/owner/plugin",
            "https://github.com/owner/plugin/blob/main/README.md",
            "https://github.com/owner/plugin?token=value",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                render_install_script([{"url": url, "steps": []}], self.model_dir)

        with self.assertRaises(ValueError):
            render_install_script([
                {"url": "https://github.com/first/plugin", "steps": []},
                {"url": "https://github.com/second/other", "directory": "plugin", "steps": []},
            ], self.model_dir)

    def test_rejects_missing_or_non_file_model_manifests(self):
        folder = self.model_dir / "directory.models.json"
        write_manifest(folder / "nested.models.json", [entry("nested.bin", b"model")])
        for name in ("missing.models.json", "../outside.models.json", folder.name):
            plan = [{"url": "https://github.com/owner/plugin", "steps": [{"models": [name]}]}]
            with self.subTest(name=name), self.assertRaises((BatchError, ValueError)):
                render_install_script(plan, self.model_dir)

    def test_checks_model_conflicts_across_plugin_plans(self):
        for name, payload in (("a", b"one"), ("b", b"two")):
            write_manifest(self.model_dir / f"{name}.models.json", [entry("same.bin", payload)])
        plan = [
            {"url": f"https://github.com/owner/{name}", "steps": [{"models": [f"{name}.models.json"]}]}
            for name in ("a", "b")
        ]
        with self.assertRaises((BatchError, ValueError)):
            render_install_script(plan, self.model_dir)

    def test_cli_writes_requested_script_and_preserves_it_on_invalid_input(self):
        scripts = self.deploy / "scripts"
        scripts.mkdir()
        for name in ("render_custom_nodes.py", "model_batch.py"):
            shutil.copy2(DEPLOY_ROOT / "scripts" / name, scripts / name)
        plan_path = self.base / "review.json"
        url = "https://github.com/owner/plugin"
        plan_path.write_text(json.dumps([{"url": url, "steps": []}]), encoding="utf-8")
        command = [sys.executable, "-B", "-X", "utf8", str(scripts / "render_custom_nodes.py"),
                   str(plan_path), "install-plugins.sh"]
        result = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        script = self.artifacts / "custom_nodes" / "install-plugins.sh"
        original = script.read_bytes()
        self.assertTrue(original.startswith(b"#!/usr/bin/env bash\n"))
        self.assertNotIn(b"\r", original)
        missing = [{"url": url, "steps": [{"models": ["missing.models.json"]}]}]
        plan_path.write_text(json.dumps(missing), encoding="utf-8")
        result = subprocess.run(command, capture_output=True, encoding="utf-8")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(script.read_bytes(), original)
        if BASH:
            invalid = [{"url": url, "steps": [{"run": "if true; then"}]}]
            plan_path.write_text(json.dumps(invalid), encoding="utf-8")
            result = subprocess.run(command, capture_output=True, encoding="utf-8")
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertEqual(script.read_bytes(), original)

    def run_installer(self, plan, *, fail_preflight=False, existing_checkouts=()):
        custom_nodes = self.artifacts / "custom_nodes"
        custom_nodes.mkdir()
        installer = custom_nodes / "test.sh"
        installer.write_bytes(render_install_script(plan, self.model_dir).encode("utf-8"))

        scripts = self.deploy / "scripts"
        scripts.mkdir()
        (scripts / "download.sh").write_bytes(b"""\
set -eu
stage=download
if [[ "$1" == --dry-run ]]; then
    stage=preflight
    shift
fi
[[ "$1" == --comfy-root && -d "$2" ]]
shift 2
for manifest in "$@"; do
    [[ -f "$manifest" ]]
    printf '%s:%s\\n' "$stage" "${manifest##*/}" >> "$ACTION_LOG"
done
if [[ "$stage" == preflight && "$FAIL_PREFLIGHT" == 1 ]]; then
    exit 19
fi
""")
        bash_env = self.base / "mocks.sh"
        bash_env.write_bytes(b"""\
git() {
    if [[ "$1" == -C ]]; then
        command git "$@"
        return
    fi
    [[ "$1" == clone && "$2" == -- ]] || return 77
    local repo="${3##*/}"
    printf 'clone:%s\\n' "${repo%.git}" >> "$ACTION_LOG"
    mkdir -p -- "$4"
    if [[ "${repo%.git}" == first ]]; then
        touch -- "$4/requirements.txt"
    fi
}
test_comfy_python() {
    printf 'pip:%s:%s\\n' "${PWD##*/}" "$*" >> "$ACTION_LOG"
}
""")
        log = self.base / "actions.log"
        comfy_root = self.base / "Comfy UI"
        comfy_root.mkdir()
        (comfy_root / "main.py").touch()
        for directory, origin in existing_checkouts:
            target = comfy_root / "custom_nodes" / directory
            target.mkdir(parents=True)
            git = ["git", "-C", str(target)]
            subprocess.run([*git, "init", "--quiet"], check=True)
            subprocess.run([*git, "remote", "add", "origin", origin], check=True)

        env = dict(os.environ, BASH_ENV=bash_env.as_posix(), ACTION_LOG=log.as_posix(),
                   COMFYUI_PYTHON="test_comfy_python", FAIL_PREFLIGHT=str(int(fail_preflight)))
        result = subprocess.run([BASH, installer.as_posix(), comfy_root.as_posix()], cwd=self.base,
                                env=env, capture_output=True, encoding="utf-8", timeout=10)
        actions = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        return result, actions

    @unittest.skipUnless(BASH, "Bash is required to run the generated installer")
    def test_preserves_plugin_and_readme_order_with_scoped_models(self):
        write_manifest(self.model_dir / "plugin.models.json", [entry("plugin.bin", b"model")])
        write_manifest(self.model_dir / "fallback.models.json", [entry("fallback.bin", b"model")])
        write_manifest(self.model_dir / "unrelated.models.json", [entry("other.bin", b"other")])
        plan = [
            {
                "url": "https://github.com/owner/second.git/?tab=readme-ov-file#installation",
                "directory": "README-folder",
                "root_requirements": True,
                "steps": [
                    {"run": "printf 'readme:%s\\n' \"${PWD##*/}\" >> \"$ACTION_LOG\""},
                    {"models": ["plugin.models.json"]},
                    {"run": "cat >> \"$ACTION_LOG\" <<'INSTALL'\nreadme:after-model\nINSTALL"},
                ],
            },
            {
                "url": "https://github.com/owner/first",
                "steps": None,
                "root_requirements": True,
                "fallback_models": ["fallback.models.json"],
            },
            {"url": "https://github.com/owner/no-setup", "steps": [], "root_requirements": True},
            {"url": "https://github.com/owner/no-readme", "steps": None},
        ]
        result, actions = self.run_installer(plan)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(actions, [
            "clone:second",
            "readme:README-folder",
            "preflight:plugin.models.json",
            "download:plugin.models.json",
            "readme:after-model",
            "clone:first",
            "pip:first:-m pip install -r requirements.txt",
            "preflight:fallback.models.json",
            "download:fallback.models.json",
            "clone:no-setup",
            "clone:no-readme",
        ])

    @unittest.skipUnless(BASH, "Bash is required to run the generated installer")
    def test_failed_model_preflight_stops_download_and_following_plugins(self):
        write_manifest(self.model_dir / "plugin.models.json", [entry("plugin.bin", b"model")])
        plan = [
            {"url": "https://github.com/owner/first", "steps": [{"models": ["plugin.models.json"]}]},
            {"url": "https://github.com/owner/second", "steps": []},
        ]
        result, actions = self.run_installer(plan, fail_preflight=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(actions, ["clone:first", "preflight:plugin.models.json"])

    @unittest.skipUnless(BASH and shutil.which("git"), "Bash and Git are required for existing checkouts")
    def test_reuses_matching_checkout_and_stops_at_conflicting_one(self):
        plan = [
            {
                "url": "https://github.com/owner/first",
                "steps": [{"run": "printf 'setup:first\\n' >> \"$ACTION_LOG\""}],
            },
            {"url": "https://github.com/owner/second", "steps": []},
            {"url": "https://github.com/owner/third", "steps": []},
        ]
        existing_checkouts = (
            ("first", "https://github.com/owner/first"),
            ("second", "https://github.com/other/second.git"),
        )
        result, actions = self.run_installer(plan, existing_checkouts=existing_checkouts)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("second", result.stderr)
        self.assertEqual(actions, ["setup:first"])

    @unittest.skipUnless(BASH and shutil.which("git"), "Bash and Git are required for pinned checkouts")
    def test_installs_reviewed_commit_and_preserves_conflicting_checkout(self):
        source = self.base / "source"
        source.mkdir()
        git = ["git", "-C", str(source)]
        subprocess.run([*git, "init", "--quiet"], check=True)
        revisions = []
        for version in ("reviewed", "new upstream"):
            (source / "README.md").write_text(version, encoding="utf-8")
            subprocess.run([*git, "add", "README.md"], check=True)
            subprocess.run([*git, "-c", "user.name=Test", "-c", "user.email=test@example.org",
                            "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", version], check=True)
            revisions.append(subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip())

        url = "https://github.com/owner/plugin"
        plan = [{"url": url, "revision": revisions[0], "steps": [{"run": "cp README.md installed.txt"}]}]
        root = self.base / "Comfy UI"
        root.mkdir()
        installer = self.artifacts / "custom_nodes" / "install.sh"
        installer.parent.mkdir()
        installer.write_bytes(render_install_script(plan, self.model_dir).encode("utf-8"))
        env = dict(os.environ, GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_COUNT="1",
                   GIT_CONFIG_KEY_0=f"url.{source.as_uri()}.insteadOf", GIT_CONFIG_VALUE_0=url + ".git")
        command = [BASH, installer.as_posix(), root.as_posix()]
        installed = root / "custom_nodes" / "plugin"
        marker = installed / "installed.txt"

        result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker.read_text(encoding="utf-8"), "reviewed")
        marker.unlink()
        result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(marker.read_text(encoding="utf-8"), "reviewed")

        marker.unlink()
        checkout_git = ["git", "-C", str(installed)]
        subprocess.run([*checkout_git, "checkout", "--quiet", revisions[1]], check=True)
        result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8", timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(marker.exists())
        self.assertEqual(subprocess.check_output([*checkout_git, "rev-parse", "HEAD"], text=True).strip(),
                         revisions[1])


if __name__ == "__main__":
    unittest.main()

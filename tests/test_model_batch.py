import hashlib
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "skills" / "comfyui-model-manager" / "scripts" / "model_batch.py"
SPEC = importlib.util.spec_from_file_location("model_batch", MODULE_PATH)
model_batch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(model_batch)


def entry(filename, data, directory="models/checkpoints", component="checkpoint"):
    sha = hashlib.sha256(data).hexdigest()
    return {
        "component": component,
        "filename": filename,
        "url": f"https://cnb.cool/example/repo/-/lfs/{sha}?name={filename}",
        "directory": directory,
        "precision": "bf16",
        "size_bytes": len(data),
        "sha256": sha,
        "source_verification": {
            "original_url": f"https://huggingface.co/example/repo/resolve/main/{filename}",
            "cnb_file_url": f"https://cnb.cool/example/repo/-/blob/main/{filename}",
            "verified_at": "2026-10-20T00:00:00Z",
            "evidence": {
                "method": "sha256",
                "original_sha256": sha,
                "cnb_sha256": sha,
            },
        },
    }


def write_manifest(path, entries, name="test models"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "name": name, "files": entries}),
                    encoding="utf-8")
    return path


class FakeTransport:
    def __init__(self, payloads, fail_transfer=None):
        self.payloads = payloads
        self.fail_transfer = fail_transfer
        self.probes = []
        self.transfers = []

    def probe(self, task, length, expected_prefix_sha256=None):
        data = self.payloads[task.filename]
        self.probes.append((task.filename, length, expected_prefix_sha256))
        if expected_prefix_sha256 is not None:
            self.assert_prefix(data[:length], expected_prefix_sha256)

    @staticmethod
    def assert_prefix(data, expected):
        if hashlib.sha256(data).hexdigest() != expected:
            model_batch.fail("fake prefix mismatch")

    def transfer(self, task, fd, resume, slot=None):
        self.transfers.append((task.filename, resume))
        if task.filename == self.fail_transfer:
            model_batch.fail("simulated transfer failure", stage="execute")
        data = self.payloads[task.filename]
        if resume:
            offset = os.lseek(fd, 0, os.SEEK_END)
        else:
            os.ftruncate(fd, 0)
            offset = os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, data[offset:])


class ModelBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = pathlib.Path(self.temp.name)
        self.comfy = self.base / "Comfy UI 中文"
        self.comfy.mkdir()
        self.manifests = self.base / "模型 清单"
        self.manifests.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def run_mutation(self, operation, inputs, transport=None):
        with mock.patch.object(model_batch, "require_linux", lambda: None):
            return model_batch.run_batch(operation, self.comfy, inputs, transport=transport)

    def test_recursive_discovery_and_identical_deduplication(self):
        data = b"same-model"
        first = write_manifest(self.manifests / "a.models.json", [entry("same.bin", data)])
        write_manifest(self.manifests / "nested" / "b.models.json", [entry("same.bin", data)])
        tasks = model_batch.load_tasks([self.manifests, first])
        self.assertEqual(1, len(tasks))
        self.assertEqual(2, len(tasks[0].references))

    def test_same_target_conflict_fails_before_mutation(self):
        write_manifest(self.manifests / "a.models.json", [entry("same.bin", b"one")])
        write_manifest(self.manifests / "b.models.json", [entry("same.bin", b"two")])
        with self.assertRaises(model_batch.BatchError):
            model_batch.load_tasks([self.manifests])
        self.assertFalse((self.comfy / "models").exists())

    def test_path_traversal_and_placeholder_are_rejected(self):
        bad = entry("bad.bin", b"data")
        bad["directory"] = "models/../outside"
        path = write_manifest(self.manifests / "bad.models.json", [bad])
        with self.assertRaises(model_batch.BatchError):
            model_batch.load_tasks([path])
        bad = entry("pending.bin", b"data")
        bad["url"] = "https://cnb.cool/pending"
        write_manifest(path, [bad])
        with self.assertRaises(model_batch.BatchError):
            model_batch.load_tasks([path])

    def test_download_then_verified_skip_and_delete(self):
        data = b"small model content\0\1"
        manifest = write_manifest(self.manifests / "ok.models.json", [entry("模型.bin", data)])
        transport = FakeTransport({"模型.bin": data})
        report = self.run_mutation("download", [manifest], transport)
        target = self.comfy / "models" / "checkpoints" / "模型.bin"
        self.assertEqual("success", report["status"], report)
        self.assertEqual(data, target.read_bytes())
        self.assertFalse(target.with_name(target.name + ".part").exists())
        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual(1, report["counts"]["verified_skipped"])
        report = self.run_mutation("delete", [manifest])
        self.assertEqual("success", report["status"])
        self.assertFalse(target.exists())
        self.assertTrue(manifest.exists())

    def test_delete_preflight_is_all_or_nothing(self):
        entries = [entry("a.bin", b"a"), entry("missing.bin", b"b")]
        manifest = write_manifest(self.manifests / "delete.models.json", entries)
        target = self.comfy / "models" / "checkpoints" / "a.bin"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"a")
        report = self.run_mutation("delete", [manifest])
        self.assertEqual("failed", report["status"])
        self.assertEqual("preflight", report["phase"])
        self.assertTrue(target.exists())

    def test_execution_failure_stops_later_downloads(self):
        payloads = {"a.bin": b"a", "b.bin": b"b", "c.bin": b"c"}
        manifest = write_manifest(
            self.manifests / "batch.models.json",
            [entry(name, data) for name, data in payloads.items()],
        )
        transport = FakeTransport(payloads, fail_transfer="b.bin")
        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("failed", report["status"])
        self.assertEqual("execute", report["phase"])
        self.assertTrue((self.comfy / "models" / "checkpoints" / "a.bin").exists(), report)
        self.assertFalse((self.comfy / "models" / "checkpoints" / "c.bin").exists())
        self.assertEqual([("a.bin", False), ("b.bin", False)], transport.transfers)
        self.assertEqual(1, report["counts"]["not_executed"])

    def test_safe_resume_requires_matching_state_and_prefix(self):
        data = b"prefix-and-suffix"
        item = entry("resume.bin", data)
        manifest = write_manifest(self.manifests / "resume.models.json", [item])
        parent = self.comfy / "models" / "checkpoints"
        parent.mkdir(parents=True)
        part = parent / "resume.bin.part"
        prefix = data[:6]
        part.write_bytes(prefix)
        state = {
            "schema_version": 1,
            "identity": {
                "url": item["url"], "sha256": item["sha256"],
                "size_bytes": item["size_bytes"], "filename": item["filename"],
            },
            "part_size": len(prefix),
            "part_sha256": hashlib.sha256(prefix).hexdigest(),
        }
        (parent / "resume.bin.part.state.json").write_text(json.dumps(state), encoding="utf-8")
        transport = FakeTransport({"resume.bin": data})
        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("success", report["status"], report)
        self.assertEqual(data, (parent / "resume.bin").read_bytes())
        self.assertEqual([("resume.bin", True)], transport.transfers)

    def test_mismatched_existing_file_is_preserved(self):
        data = b"expected"
        manifest = write_manifest(self.manifests / "existing.models.json", [entry("x.bin", data)])
        target = self.comfy / "models" / "checkpoints" / "x.bin"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"different")
        transport = FakeTransport({"x.bin": data})
        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("failed", report["status"])
        self.assertEqual(b"different", target.read_bytes())
        self.assertEqual([], transport.transfers)

    def test_dry_run_does_not_create_model_directories(self):
        data = b"preview"
        manifest = write_manifest(self.manifests / "preview.models.json", [entry("p.bin", data)])
        transport = FakeTransport({"p.bin": data})
        report = model_batch.run_batch("download", self.comfy, [manifest],
                                       dry_run=True, transport=transport)
        self.assertEqual("preview", report["status"])
        self.assertFalse((self.comfy / "models").exists())
        self.assertEqual([], transport.transfers)


if __name__ == "__main__":
    unittest.main()

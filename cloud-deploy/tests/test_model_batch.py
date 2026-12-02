import hashlib
import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock


DEPLOY_ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE_PATH = DEPLOY_ROOT / "scripts" / "model_batch.py"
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
            "original_url": f"https://cnb.cool/example/repo/-/blob/main/{filename}",
            "cnb_file_url": f"https://cnb.cool/example/repo/-/blob/main/{filename}",
            "verified_at": "2026-10-20T00:00:00Z",
            "evidence": {
                "method": "cnb-lfs-sha256",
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

    def test_public_file_page_matches_manifest(self):
        item = entry("test.bin", b"data")
        verification = item["source_verification"]
        path = write_manifest(self.manifests / "mirror.models.json", [item])
        self.assertEqual(4, model_batch.load_tasks([path])[0].size_bytes)

        verification["cnb_file_url"] = "https://cnb.cool/other/repo/-/blob/main/test.bin"
        write_manifest(path, [item])
        with self.assertRaisesRegex(model_batch.BatchError, "CNB 文件页"):
            model_batch.load_tasks([path])

    def test_legacy_manifest_uses_cnb_download_metadata(self):
        item = entry("test.bin", b"data")
        verification = item["source_verification"]
        verification["original_url"] = "https://huggingface.co/example/repo/resolve/main/test.bin"
        verification["evidence"]["method"] = "sha256"
        path = write_manifest(self.manifests / "legacy.models.json", [item])
        self.assertEqual(4, model_batch.load_tasks([path])[0].size_bytes)

    def test_verification_timestamp_accepts_powershell_precision(self):
        item = entry("test.bin", b"data")
        verification = item["source_verification"]
        verification["verified_at"] = "2026-11-23T10:18:28.2937205+00:00"
        path = write_manifest(self.manifests / "timestamp.models.json", [item])
        self.assertEqual(1, len(model_batch.load_tasks([path])))

        verification["verified_at"] = "2026-11-23T10:18:28.2937205"
        write_manifest(path, [item])
        with self.assertRaisesRegex(model_batch.BatchError, "verified_at"):
            model_batch.load_tasks([path])

    def test_cnb_manifest_checks_mapped_path_and_probe_without_pointer(self):
        item = entry("model.bin", b"data")
        verification = item["source_verification"]
        verification["original_url"] = "https://huggingface.co/example/repo/resolve/main/model.bin"
        verification["cnb_file_url"] = "https://cnb.cool/ai-models/example/repo/-/blob/main/model.bin"
        item["url"] = item["url"].replace("cnb.cool/example/", "cnb.cool/ai-models/example/")
        probe = {
            "url": item["url"],
            "checked_at": "2026-10-19T00:00:00Z",
            "status": 206,
            "content_range": "bytes 0-3/4",
            "content_type": "application/octet-stream",
            "bytes_read": 4,
        }
        verification["evidence"] = {
            "method": "cnb-lfs-sha256",
            "entry_probe": probe,
        }
        path = write_manifest(self.manifests / "cnb-entry.models.json", [item])
        self.assertEqual(4, model_batch.load_tasks([path])[0].size_bytes)

        probe["content_range"] = "bytes 0-3/5"
        write_manifest(path, [item])
        with self.assertRaisesRegex(model_batch.BatchError, "范围探测证据"):
            model_batch.load_tasks([path])

        probe["content_range"] = "bytes 0-3/4"
        probe["url"] = item["url"].replace("/ai-models/", "/")
        write_manifest(path, [item])
        with self.assertRaisesRegex(model_batch.BatchError, "范围探测证据"):
            model_batch.load_tasks([path])

        probe["url"] = item["url"]
        verification["original_url"] = verification["original_url"].replace("/main/", "/dev/")
        write_manifest(path, [item])
        with self.assertRaisesRegex(model_batch.BatchError, "仓库、ref 与路径"):
            model_batch.load_tasks([path])

    def test_source_probe_reads_only_prefix_and_uses_range_total(self):
        url = entry("test.bin", b"data")["url"]
        transport = model_batch.HTTPTransport()
        response = mock.MagicMock(url=url, status=206, headers={
            "Content-Type": "application/octet-stream",
            "Content-Range": "bytes 0-3/1000",
            "Content-Length": "4",
        })
        response.read.return_value = b"data"
        transport.opener = mock.MagicMock()
        transport.opener.open.return_value.__enter__.return_value = response

        observation = transport.probe_entry(url, length=4)
        self.assertEqual(1000, observation["size_bytes"])
        self.assertEqual(206, observation["status"])
        response.read.assert_called_once_with(4)

        response.read.reset_mock()
        response.status = 200
        with self.assertRaisesRegex(model_batch.BatchError, "HTTP 206"):
            transport.probe_entry(url, length=4)
        response.read.assert_not_called()

    def test_verify_sources_compares_exact_sizes_before_accepting_batch(self):
        first = entry("a.bin", b"first")
        second = entry("b.bin", b"second")
        path = write_manifest(self.manifests / "verify.models.json", [first, second])
        with mock.patch.object(model_batch.HTTPTransport, "probe_entry",
                               side_effect=[{"status": 206, "size_bytes": 5},
                                            {"status": 206, "size_bytes": 6}]) as probe:
            report = model_batch.verify_sources([path])
        self.assertEqual("success", report["status"])
        self.assertEqual([mock.call(first["url"]), mock.call(second["url"])],
                         probe.call_args_list)
        self.assertEqual(2, len(report["verified"]))
        self.assertEqual(second["sha256"], report["verified"][1]["sha256"])

        with mock.patch.object(model_batch.HTTPTransport, "probe_entry",
                               return_value={"status": 206, "size_bytes": 6}) as probe:
            report = model_batch.verify_sources([path])
        self.assertEqual("failed", report["status"])
        self.assertEqual("models/checkpoints/a.bin", report["failure"]["item"]["file"])
        self.assertEqual([], report["verified"])
        probe.assert_called_once_with(first["url"])
        self.assertFalse((self.comfy / "models").exists())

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

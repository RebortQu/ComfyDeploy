import contextlib
import hashlib
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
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


def write_manifest(path, entries, name="test models", **fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": 1, "name": name, "files": entries, **fields}),
                    encoding="utf-8")
    return path


class FakeTransport:
    def __init__(self, payloads, fail_transfer=None):
        self.payloads = payloads
        self.fail_transfer = fail_transfer
        self.probes = []
        self.transfers = []

    def probe(self, task, length, expected_prefix_sha256=None, *, require_range=False):
        data = self.payloads[task.filename]
        self.probes.append((task.filename, length, expected_prefix_sha256, require_range))
        if expected_prefix_sha256 is not None:
            self.assert_prefix(data[:length], expected_prefix_sha256)

    @staticmethod
    def assert_prefix(data, expected):
        if hashlib.sha256(data).hexdigest() != expected:
            model_batch.fail("fake prefix mismatch")

    def transfer(self, task, workspace):
        resume = workspace.stat("payload") is not None
        self.transfers.append((task.filename, resume))
        data = self.payloads[task.filename]
        if task.filename == self.fail_transfer:
            fd = workspace.open("payload", os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            with os.fdopen(fd, "wb") as output:
                output.write(data[:len(data) // 2])
            control_fd = workspace.open("payload.aria2", os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
            with os.fdopen(control_fd, "wb") as control:
                control.write(b"simulated aria2 control state")
            model_batch.fail("simulated transfer failure", stage="execute")
        fd = workspace.open("payload", os.O_RDWR | os.O_CREAT)
        with os.fdopen(fd, "r+b") as output:
            prefix = output.read()
            if prefix != data[:len(prefix)]:
                model_batch.fail("fake staged prefix mismatch", stage="execute")
            output.write(data[len(prefix):])
        if workspace.stat("payload.aria2") is not None:
            workspace.unlink("payload.aria2")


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

    def test_omitted_subdirectories_preserves_existing_directories(self):
        manifest = write_manifest(self.manifests / "legacy-paths.models.json", [
            entry("qwen-v2.bin", b"model", "models/diffusion_models"),
            entry("vae.bin", b"vae", "models/vae/existing"),
            entry("plugin.bin", b"plugin", "custom_nodes/example/weights"),
        ])
        self.assertEqual([
            "custom_nodes/example/weights/plugin.bin",
            "models/diffusion_models/qwen-v2.bin",
            "models/vae/existing/vae.bin",
        ], [task.relative for task in model_batch.load_tasks([manifest])])

    def test_subdirectories_are_shared_across_categories_and_selective(self):
        manifest = write_manifest(self.manifests / "subdirectories.models.json", [
            entry("diffusion.bin", b"model", "models/diffusion_models/${qwen}"),
            entry("vae.bin", b"vae", "models/vae/${qwen}/"),
            entry("encoder.bin", b"encoder", "models/text_encoders/${other}"),
            entry("unchanged.bin", b"unchanged", "models/loras"),
        ], subdirectories={"qwen": "qwen/v2/", "other": "encoder/v1"})
        tasks = model_batch.load_tasks([manifest])
        self.assertEqual([
            "models/diffusion_models/qwen/v2/diffusion.bin",
            "models/loras/unchanged.bin",
            "models/text_encoders/encoder/v1/encoder.bin",
            "models/vae/qwen/v2/vae.bin",
        ], [task.relative for task in tasks])

    def test_subdirectory_key_accepts_unicode_and_hyphen(self):
        for key, value in (("\u6a21\u578b-v2", "qwen/v2"), ("todo", "pending/v2")):
            with self.subTest(key=key, value=value):
                manifest = write_manifest(self.manifests / "unicode-key.models.json", [
                    entry("model.bin", b"data", "models/vae/${" + key + "}"),
                ], subdirectories={key: value})
                self.assertEqual("models/vae/" + value + "/model.bin",
                                 model_batch.load_tasks([manifest])[0].relative)

    def test_subdirectory_mapping_is_local_to_each_manifest(self):
        first = write_manifest(self.manifests / "a.models.json", [
            entry("model.bin", b"data", "models/vae/${family}"),
        ], subdirectories={"family": "qwen/v1"})
        second = write_manifest(self.manifests / "b.models.json", [
            entry("model.bin", b"data", "models/vae/${family}"),
        ], subdirectories={"family": "qwen/v2"})
        self.assertEqual(["models/vae/qwen/v1/model.bin", "models/vae/qwen/v2/model.bin"],
                         [task.relative for task in model_batch.load_tasks([first, second])])
        write_manifest(second, [entry("model.bin", b"data", "models/vae/${family}")])
        with self.assertRaises(model_batch.BatchError):
            model_batch.load_tasks([first, second])

    def test_invalid_subdirectory_mappings_fail_before_mutation(self):
        path = self.manifests / "invalid-subdirectory.models.json"
        invalid_values = [None, {}, [], "qwen", {"qwen": None}, {"qwen": 1},
                          {"qwen": ""}, {"qwen": " qwen"}, {"qwen": "qwen "},
                          {"qwen": "/absolute"}, {"qwen": "C:/outside"},
                          {"qwen": "qwen\\v2"}, {"qwen": "."}, {"qwen": ".."},
                          {"qwen": "qwen/../outside"}, {"qwen": "qwen/./v2"},
                          {"qwen": "qwen//v2"}, {"qwen": "qwen\nv2"},
                          {"qwen": "${other}"}, {"qwen": "qwen/${other}"},
                          {"": "qwen"}, {"bad key": "qwen"}, {"bad/key": "qwen"}]
        for mapping in invalid_values:
            with self.subTest(mapping=mapping):
                write_manifest(path, [entry("model.bin", b"data", "models/vae/${qwen}")],
                               subdirectories=mapping)
                with self.assertRaises(model_batch.BatchError):
                    model_batch.load_tasks([path])
                self.assertFalse((self.comfy / "models").exists())

    def test_subdirectory_mapping_rejects_duplicate_values_and_unused_keys(self):
        path = self.manifests / "redundant-subdirectories.models.json"
        write_manifest(path, [
            entry("a.bin", b"a", "models/vae/${first}"),
            entry("b.bin", b"b", "models/diffusion_models/${second}"),
        ], subdirectories={"first": "qwen/", "second": "qwen"})
        with self.assertRaises(model_batch.BatchError):
            model_batch.load_tasks([path])
        write_manifest(path, [entry("a.bin", b"a", "models/vae/${first}")],
                       subdirectories={"first": "qwen", "unused": "other"})
        with self.assertRaises(model_batch.BatchError):
            model_batch.load_tasks([path])

    def test_invalid_subdirectory_references_are_rejected(self):
        path = self.manifests / "invalid-reference.models.json"
        invalid_directories = [
            "models/vae/${missing}", "models/vae/${qwen", "models/vae/${}",
            "models/vae/$qwen", "models/vae/prefix-${qwen}",
            "models/vae/${qwen}/suffix", "models/vae/${qwen}/${qwen}",
            "custom_nodes/example/${qwen}", "models/${qwen}",
            "models/vae/nested/${qwen}", "${qwen}/models/vae",
            "models/${other}/${qwen}",
        ]
        for directory in invalid_directories:
            with self.subTest(directory=directory):
                write_manifest(path, [entry("model.bin", b"data", directory)],
                               subdirectories={"qwen": "qwen/v2"})
                with self.assertRaises(model_batch.BatchError):
                    model_batch.load_tasks([path])

    def test_subdirectory_references_do_not_expand_environment_variables(self):
        manifest = write_manifest(self.manifests / "environment.models.json", [
            entry("model.bin", b"data", "models/vae/${HOME}"),
        ])
        with mock.patch.dict(os.environ, {"HOME": "qwen"}):
            with self.assertRaises(model_batch.BatchError):
                model_batch.load_tasks([manifest])

    def test_subdirectory_expansion_precedes_deduplication_and_conflicts(self):
        first = write_manifest(self.manifests / "a.models.json", [
            entry("same.bin", b"same", "models/vae/${family}"),
        ], subdirectories={"family": "qwen/v2"})
        second = write_manifest(self.manifests / "b.models.json", [
            entry("same.bin", b"same", "models/vae/qwen/v2"),
        ])
        tasks = model_batch.load_tasks([first, second])
        self.assertEqual(1, len(tasks))
        self.assertEqual(2, len(tasks[0].references))
        self.assertEqual("models/vae/qwen/v2/same.bin", tasks[0].relative)
        write_manifest(second, [entry("same.bin", b"different", "models/vae/qwen/v2")])
        transport = FakeTransport({"same.bin": b"same"})
        report = self.run_mutation("download", [first, second], transport)
        self.assertEqual("failed", report["status"])
        self.assertEqual("preflight", report["phase"])
        self.assertFalse((self.comfy / "models").exists())
        self.assertEqual([], transport.probes)

    def test_subdirectory_expansion_precedes_file_directory_conflict_check(self):
        manifest = write_manifest(self.manifests / "prefix-conflict.models.json", [
            entry("qwen", b"file", "models/vae"),
            entry("model.bin", b"model", "models/vae/${family}"),
        ], subdirectories={"family": "qwen/v2"})
        with self.assertRaises(model_batch.BatchError):
            model_batch.load_tasks([manifest])

    def test_subdirectory_download_preview_and_delete_use_expanded_path(self):
        data = b"nested model"
        manifest = write_manifest(self.manifests / "nested-path.models.json", [
            entry("model.bin", data, "models/diffusion_models/${family}"),
        ], subdirectories={"family": "qwen/v2"})
        transport = FakeTransport({"model.bin": data})
        relative = "models/diffusion_models/qwen/v2/model.bin"
        target = self.comfy / relative
        report = model_batch.run_batch("download", self.comfy, [manifest],
                                       dry_run=True, transport=transport)
        self.assertEqual("preview", report["status"], report)
        self.assertEqual(relative, report["tasks"][0]["file"])
        self.assertFalse((self.comfy / "models").exists())
        self.assertEqual([], transport.transfers)

        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("success", report["status"], report)
        self.assertEqual(data, target.read_bytes())
        self.assertEqual(relative, report["completed"][0]["file"])
        self.assertFalse((self.comfy / "models/diffusion_models/${family}").exists())

        paths_before = set(self.comfy.rglob("*"))
        report = model_batch.run_batch("delete", self.comfy, [manifest], dry_run=True)
        self.assertEqual("preview", report["status"], report)
        self.assertEqual(relative, report["tasks"][0]["file"])
        self.assertEqual(paths_before, set(self.comfy.rglob("*")))
        self.assertEqual(data, target.read_bytes())
        report = self.run_mutation("delete", [manifest])
        self.assertEqual("success", report["status"], report)
        self.assertEqual(relative, report["completed"][0]["file"])
        self.assertFalse(target.exists())
        self.assertTrue(manifest.exists())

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

    def test_interrupted_aria2_download_resumes_before_publishing(self):
        filename = "interrupted.bin"
        data = b"model payload split across multiple transfer steps"
        manifest = write_manifest(self.manifests / "interrupted.models.json", [entry(filename, data)])
        target = self.comfy / "models" / "checkpoints" / filename
        transport = FakeTransport({filename: data}, fail_transfer=filename)

        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("failed", report["status"], report)
        self.assertEqual("execute", report["phase"])
        self.assertFalse(target.exists())
        self.assertEqual([(filename, False)], transport.transfers)

        transport.fail_transfer = None
        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("success", report["status"], report)
        self.assertEqual(data, target.read_bytes())
        self.assertEqual([(filename, False), (filename, True)], transport.transfers)
        self.assertEqual((filename, len(data), None, True), transport.probes[-1])
        self.assertEqual([target], list(target.parent.iterdir()))

    def test_incorrect_resumed_bytes_are_not_published(self):
        filename = "incorrect.bin"
        data = b"model payload split across multiple transfer steps"
        manifest = write_manifest(self.manifests / "incorrect.models.json", [entry(filename, data)])
        target = self.comfy / "models" / "checkpoints" / filename
        transport = FakeTransport({filename: data}, fail_transfer=filename)
        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("failed", report["status"], report)

        transport.fail_transfer = None
        transport.payloads[filename] = data[:-1] + b"!"
        report = self.run_mutation("download", [manifest], transport)
        self.assertEqual("failed", report["status"], report)
        self.assertEqual("execute", report["phase"])
        self.assertIn("SHA-256", report["failure"]["reason"])
        self.assertEqual([(filename, False), (filename, True)], transport.transfers)
        self.assertFalse(target.exists())
        self.assertTrue(target.with_name(filename + ".aria2-work").is_dir())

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

    def test_dry_run_does_not_install_aria2(self):
        manifest = write_manifest(self.manifests / "preview.models.json", [entry("p.bin", b"preview")])
        with mock.patch.object(model_batch.HTTPTransport, "probe") as probe, \
             mock.patch.object(model_batch, "ensure_aria2") as ensure_aria2:
            report = model_batch.run_batch("download", self.comfy, [manifest], dry_run=True)
        self.assertEqual("preview", report["status"], report)
        probe.assert_called_once()
        ensure_aria2.assert_not_called()


class Aria2TransferTests(unittest.TestCase):
    def setUp(self):
        self.transport = model_batch.HTTPTransport()
        self.transport.aria2 = "/bin/aria2c"
        self.task = SimpleNamespace(url="https://cnb.cool/example/model")
        self.workspace = SimpleNamespace(fd=42)

    def test_streams_only_progress_to_stderr_before_wait(self):
        initial = "[#abc123 0B/0B CN:1 DL:0B]"
        progress = "[#abc123 1.0MiB/5.0MiB(20%) CN:4 DL:1.0MiB ETA:4s]"
        stream = io.BytesIO((
            f"{initial}\n"
            "ERROR URI=https://cdn.example/model?signature=private\n"
            f"{progress} https://cdn.example/model?signature=private\n"
            f"\x1b[31m{progress}\x1b[0m\n"
            f"{progress}\n"
        ).encode("ascii"))
        process = mock.Mock(stderr=stream)
        stdout, stderr = io.StringIO(), io.StringIO()

        def wait():
            self.assertEqual("", stdout.getvalue())
            self.assertEqual(f"{initial}\n{progress}\n", stderr.getvalue())
            return 13

        process.wait.side_effect = wait
        with mock.patch.object(model_batch.subprocess, "Popen", return_value=process), \
             contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            with self.assertRaises(model_batch.BatchError) as error:
                self.transport.transfer(self.task, self.workspace)
        self.assertEqual("execute", error.exception.stage)
        self.assertIn("13", str(error.exception))
        self.assertNotIn("signature", str(error.exception))
        self.assertTrue(stream.closed)
        process.wait.assert_called_once_with()
        process.terminate.assert_not_called()

    def test_updates_the_same_line_on_a_terminal(self):
        first = "[#abc123 999GiB/1,000GiB(99%) CN:4 DL:1.0GiB ETA:1s]"
        second = "[#abc123 1,000GiB/1,000GiB(100%) CN:0]"
        stream = io.BytesIO(f"{first}\n{second}\n".encode("ascii"))
        process = mock.Mock(stderr=stream)
        process.wait.return_value = 0
        stderr = io.StringIO()
        with mock.patch.object(model_batch.subprocess, "Popen", return_value=process), \
             contextlib.redirect_stderr(stderr), mock.patch.object(stderr, "isatty", return_value=True):
            self.transport.transfer(self.task, self.workspace)
        output = stderr.getvalue()
        self.assertIn(f"\r{first}", output)
        self.assertIn(f"\r{second}", output)
        self.assertEqual(1, output.count("\n"))
        self.assertTrue(output.endswith("\n"))

    def test_interrupting_the_read_reaps_aria2(self):
        class InterruptedStream(io.BytesIO):
            def readline(self, size=-1):
                raise KeyboardInterrupt

            __next__ = readline

        stream = InterruptedStream()
        process = mock.Mock(stderr=stream)
        process.wait.side_effect = [model_batch.subprocess.TimeoutExpired("aria2c", 5), -9]
        with mock.patch.object(model_batch.subprocess, "Popen", return_value=process):
            with self.assertRaises(KeyboardInterrupt):
                self.transport.transfer(self.task, self.workspace)
        self.assertTrue(stream.closed)
        self.assertEqual([
            mock.call.terminate(), mock.call.wait(timeout=5), mock.call.kill(), mock.call.wait(),
        ], process.method_calls)


class Aria2SetupTests(unittest.TestCase):
    def test_existing_aria2_skips_installation(self):
        with mock.patch.object(model_batch.shutil, "which", return_value="/bin/aria2c") as which, \
             mock.patch.object(model_batch.subprocess, "run") as run:
            self.assertEqual(os.path.abspath("/bin/aria2c"), model_batch.ensure_aria2())
        which.assert_called_once_with("aria2c")
        run.assert_not_called()

    def test_apt_updates_indexes_before_installing_aria2(self):
        with mock.patch.object(model_batch.shutil, "which", side_effect=[None, "/bin/apt-get", "/bin/aria2c"]), \
             mock.patch.object(model_batch.os, "geteuid", return_value=0, create=True), \
             mock.patch.object(model_batch.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            self.assertEqual(os.path.abspath("/bin/aria2c"), model_batch.ensure_aria2())
        self.assertEqual([
            ["/bin/apt-get", "update"],
            ["/bin/apt-get", "install", "-y", "aria2"],
        ], [call.args[0] for call in run.call_args_list])

    def test_apt_install_runs_after_index_update_failure(self):
        with mock.patch.object(model_batch.shutil, "which", side_effect=[None, "/bin/apt-get", "/bin/aria2c"]), \
             mock.patch.object(model_batch.os, "geteuid", return_value=0, create=True), \
             mock.patch.object(model_batch.subprocess, "run", side_effect=[
                 mock.Mock(returncode=100), mock.Mock(returncode=0),
             ]) as run:
            self.assertEqual(os.path.abspath("/bin/aria2c"), model_batch.ensure_aria2())
        self.assertEqual([
            ["/bin/apt-get", "update"],
            ["/bin/apt-get", "install", "-y", "aria2"],
        ], [call.args[0] for call in run.call_args_list])

    def test_apt_install_reports_failed_update_and_install(self):
        with mock.patch.object(model_batch.shutil, "which", side_effect={"apt-get": "/bin/apt-get"}.get), \
             mock.patch.object(model_batch.os, "geteuid", return_value=0, create=True), \
             mock.patch.object(model_batch.subprocess, "run", side_effect=[
                 mock.Mock(returncode=100), mock.Mock(returncode=101),
             ]) as run:
            with self.assertRaises(model_batch.BatchError) as error:
                model_batch.ensure_aria2()
        self.assertEqual("execute", error.exception.stage)
        self.assertIn("刷新索引退出码 100", str(error.exception))
        self.assertIn("安装退出码 101", str(error.exception))
        self.assertIn("aria2", error.exception.fix)
        self.assertEqual(2, run.call_count)


if __name__ == "__main__":
    unittest.main()

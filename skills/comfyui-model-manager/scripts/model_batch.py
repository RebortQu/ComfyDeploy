#!/usr/bin/env python3
"""Fail-closed CNB model batches. Python 3 standard library; Linux mutations only."""

import argparse
import contextlib
import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field


HEX256 = re.compile(r"[0-9a-f]{64}\Z")
CHUNK = 1024 * 1024
MAX_MANIFEST_BYTES = 16 * CHUNK
MAX_STATE_BYTES = 64 * 1024
STATE_SUFFIX = ".part.state.json"
LOCK_SUPPORTED = sys.platform.startswith("linux")


class BatchError(Exception):
    def __init__(self, reason, *, stage="preflight", item=None, fix=None):
        super().__init__(reason)
        self.reason, self.stage, self.item = reason, stage, item
        self.fix = fix or "修正此项后重新运行；程序不会自动重试或切换来源。"


def fail(reason, **kwargs):
    raise BatchError(reason, **kwargs)


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            fail("JSON 含重复字段: " + key)
        result[key] = value
    return result


def decode_json(raw, description):
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=strict_object,
                          parse_constant=lambda value: fail("JSON 非法数值: " + value))
    except (UnicodeError, json.JSONDecodeError) as exc:
        fail(f"{description} 不是有效 UTF-8 JSON: {exc}")


def snapshot(st):
    # CPython on Windows can report slightly different st_ctime_ns values for
    # fstat() and lstat() on the same unchanged file. Windows is dry-run only,
    # so compare the stable identity fields there; Linux mutations retain ctime.
    core = (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_nlink)
    return core + ((st.st_ctime_ns,) if LOCK_SUPPORTED else ())


def regular(st, description):
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        fail(f"{description} 必须是普通文件，且不能是符号链接或硬链接。")


def check_absolute_path(path):
    """Reject links at every existing level, including the supplied root."""
    path = pathlib.Path(os.path.abspath(path))
    for current in reversed((path,) + tuple(path.parents)):
        try:
            st = current.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            fail(f"拒绝符号链接或重解析点路径: {current}")
    return path


def text_field(obj, key):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        fail(f"字段 {key} 必须是非空、无首尾空白的文本。")
    if any(ord(c) < 32 for c in value) or any(x in value.lower() for x in
            ("<", ">", "待补全", "待核实", "placeholder", "pending", "todo")):
        fail(f"字段 {key} 含控制字符或占位内容。")
    return value


def https_url(value, description, cnb=False):
    try:
        parsed = urllib.parse.urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.fragment or parsed.port not in (None, 443)):
            fail(f"{description} 必须是无凭据的 HTTPS 地址。")
        if cnb and parsed.hostname.lower() != "cnb.cool":
            fail(f"{description} 必须使用 cnb.cool。")
        return parsed
    except ValueError as exc:
        fail(f"{description} 地址无效: {exc}")


def digest_field(obj, key):
    value = text_field(obj, key)
    if not HEX256.fullmatch(value):
        fail(f"字段 {key} 必须是 64 位小写 SHA-256。")
    return value


def relative_directory(value):
    if "\\" in value or ":" in value or value.startswith("/"):
        fail("directory 必须是相对于 ComfyUI 根目录的 POSIX 目录。")
    pieces = value.rstrip("/").split("/")
    if not pieces or any(p in ("", ".", "..") for p in pieces):
        fail("directory 不允许空段、. 或 ..。")
    return "/".join(pieces)


@dataclass
class Task:
    component: str
    filename: str
    directory: str
    url: str
    sha256: str
    size_bytes: int
    precision: str
    references: list = field(default_factory=list)
    mode: str = "new"
    snapshots: dict = field(default_factory=dict)
    partial_size: int = 0
    partial_sha256: str = ""

    @property
    def relative(self):
        return self.directory + "/" + self.filename

    def describe(self):
        return {"file": self.relative, "component": self.component,
                "manifests": self.references}

    def identity(self):
        return {"url": self.url, "sha256": self.sha256,
                "size_bytes": self.size_bytes, "filename": self.filename}


def parse_task(entry, manifest):
    if not isinstance(entry, dict):
        fail("files 中的每个条目必须是对象。")
    component = text_field(entry, "component")
    filename = text_field(entry, "filename")
    if (filename in (".", "..") or any(c in filename for c in "/\\:")
            or filename.endswith((".part", STATE_SUFFIX))):
        fail("filename 必须是单个文件名，不能含路径或使用内部部分文件后缀。")
    directory = relative_directory(text_field(entry, "directory"))
    precision = text_field(entry, "precision")
    if precision.lower() in ("unknown", "n/a", "未知"):
        fail("precision 未确定，不能执行正式清单。")
    sha = digest_field(entry, "sha256")
    size = entry.get("size_bytes")
    if type(size) is not int or size <= 0:
        fail("size_bytes 必须是来源核实得到的正整数。")
    url = text_field(entry, "url")
    parsed = https_url(url, "下载入口", cnb=True)
    match = re.fullmatch(r"/.+/-/lfs/([0-9a-f]{64})", parsed.path)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if (not match or match.group(1) != sha or set(query) != {"name"}
            or len(query["name"]) != 1
            or pathlib.PurePosixPath(query["name"][0]).name != filename):
        fail("下载入口必须是与 sha256 一致的 CNB /-/lfs/<SHA256>?name=<文件名> 稳定入口。")
    verification = entry.get("source_verification")
    if not isinstance(verification, dict):
        fail("缺少 source_verification 对象。")
    original = text_field(verification, "original_url")
    original_parsed = https_url(original, "原始核对来源")
    https_url(text_field(verification, "cnb_file_url"), "CNB 文件标识", cnb=True)
    verified_at = text_field(verification, "verified_at")
    try:
        timestamp = datetime.datetime.fromisoformat(verified_at.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            raise ValueError("missing timezone")
    except ValueError:
        fail("verified_at 必须是带时区的 ISO 8601 日期时间。")
    evidence = verification.get("evidence")
    if not isinstance(evidence, dict):
        fail("source_verification.evidence 必须是对象。")
    method = evidence.get("method")
    if method == "sha256":
        if any(digest_field(evidence, key) != sha
               for key in ("original_sha256", "cnb_sha256")):
            fail("原始来源、CNB 和清单的 SHA-256 不一致。")
    elif method == "cnb-lfs-sha256":
        if original_parsed.hostname.lower() != "cnb.cool":
            fail("cnb-lfs-sha256 仅适用于原输入就是 CNB 的情况。")
        if digest_field(evidence, "cnb_sha256") != sha:
            fail("CNB LFS 摘要与清单 SHA-256 不一致。")
    else:
        fail("核实依据必须是 sha256 或 cnb-lfs-sha256，文件名和大小不能单独证明一致。")
    return Task(component, filename, directory, url, sha, size, precision, [str(manifest)])


def discover(inputs):
    found = set()
    for argument in inputs:
        path = check_absolute_path(argument)
        if not path.exists():
            fail(f"输入清单或目录不存在: {path}", item={"manifest": str(path)})
        if path.is_file():
            if not path.name.endswith(".models.json"):
                fail(f"输入文件不是 *.models.json: {path}")
            found.add(path)
        elif path.is_dir():
            local = []
            def onerror(exc):
                fail(f"无法扫描清单目录: {exc}")
            for base, dirs, files in os.walk(path, followlinks=False, onerror=onerror):
                dirs[:] = sorted(d for d in dirs if not pathlib.Path(base, d).is_symlink())
                for name in sorted(files):
                    if name.endswith(".models.json"):
                        candidate = check_absolute_path(pathlib.Path(base, name))
                        local.append(candidate)
            if not local:
                fail(f"清单目录中没有 *.models.json: {path}")
            found.update(local)
        else:
            fail(f"输入既不是普通文件也不是目录: {path}")
    return sorted(found, key=lambda p: str(p))


def load_tasks(inputs):
    tasks = {}
    for manifest in discover(inputs):
        try:
            flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(manifest, flags)
            with os.fdopen(fd, "rb") as source:
                before = os.fstat(source.fileno())
                regular(before, str(manifest))
                if before.st_size > MAX_MANIFEST_BYTES:
                    fail("清单超过 16 MiB，拒绝读取。")
                raw = source.read(MAX_MANIFEST_BYTES + 1)
                if snapshot(before) != snapshot(os.fstat(source.fileno())):
                    fail("清单在读取过程中发生变化。")
            content = decode_json(raw, str(manifest))
            if not isinstance(content, dict) or type(content.get("schema_version")) is not int \
                    or content.get("schema_version") != 1:
                fail("schema_version 必须为整数 1。")
            text_field(content, "name")
            files = content.get("files")
            if not isinstance(files, list) or not files:
                fail("files 必须是非空数组。")
            for entry in files:
                task = parse_task(entry, manifest)
                previous = tasks.get(task.relative)
                if previous:
                    if (previous.sha256, previous.size_bytes, previous.precision,
                            previous.component) != (task.sha256, task.size_bytes,
                                                    task.precision, task.component):
                        fail("相同目标存在摘要、大小、精度或组件冲突。", item=task.describe())
                    # Different stable mirrors with the same verified SHA256 are identical.
                    previous.references = sorted(set(previous.references + task.references))
                else:
                    tasks[task.relative] = task
        except BatchError as exc:
            if exc.item is None:
                exc.item = {"manifest": str(manifest)}
            raise
    reserved = {}
    for task in tasks.values():
        for relative in (task.relative, task.relative + ".part", task.relative + STATE_SUFFIX):
            if relative in reserved:
                fail("模型目标与另一个任务的内部文件发生冲突。", item=task.describe())
            reserved[relative] = task
    all_paths = sorted(reserved)
    for index, path in enumerate(all_paths[:-1]):
        if all_paths[index + 1].startswith(path + "/"):
            fail("模型文件路径同时被用作另一个目标的目录。")
    return sorted(tasks.values(), key=lambda task: task.relative)


class Slot:
    """A filename in an already opened, link-free directory."""
    def __init__(self, path, fd):
        self.path, self.fd = path, fd

    def stat(self, name):
        try:
            if self.fd is not None:
                return os.stat(name, dir_fd=self.fd, follow_symlinks=False)
            return (self.path / name).lstat()
        except FileNotFoundError:
            return None

    def open(self, name, flags, mode=0o600):
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
        if self.fd is not None:
            return os.open(name, flags, mode, dir_fd=self.fd)
        return os.open(self.path / name, flags, mode)

    def unlink(self, name):
        if self.fd is not None:
            os.unlink(name, dir_fd=self.fd)
        else:
            os.unlink(self.path / name)

    def link(self, source, destination):
        if self.fd is not None:
            os.link(source, destination, src_dir_fd=self.fd, dst_dir_fd=self.fd,
                    follow_symlinks=False)
        else:
            os.link(self.path / source, self.path / destination)

    def replace(self, source, destination):
        if self.fd is not None:
            os.replace(source, destination, src_dir_fd=self.fd, dst_dir_fd=self.fd)
        else:
            os.replace(self.path / source, self.path / destination)

    def sync(self):
        if self.fd is not None:
            os.fsync(self.fd)


class SafeRoot:
    def __init__(self, path):
        self.path = check_absolute_path(path)
        if not self.path.is_dir():
            fail(f"ComfyUI 根目录不存在或不是目录: {self.path}")
        self.fd = None

    def __enter__(self):
        if LOCK_SUPPORTED:
            import fcntl
            self.fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(self.fd)
                self.fd = None
                fail("同一 ComfyUI 根目录已有批处理正在运行，无法取得独占目录锁。")
        return self

    def __exit__(self, *args):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    @contextlib.contextmanager
    def parent(self, directory, create=False):
        parts = directory.split("/")
        path = self.path
        fd = os.dup(self.fd) if self.fd is not None else None
        try:
            for part in parts:
                path = path / part
                if fd is None:
                    check_absolute_path(path)
                    if not path.exists():
                        if not create:
                            yield None
                            return
                        path.mkdir()
                    if not path.is_dir():
                        fail(f"目标父路径不是目录: {path}")
                else:
                    try:
                        child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                        dir_fd=fd)
                    except FileNotFoundError:
                        if not create:
                            yield None
                            return
                        os.mkdir(part, 0o755, dir_fd=fd)
                        child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                        dir_fd=fd)
                    os.close(fd)
                    fd = child
            yield Slot(path, fd)
        finally:
            if fd is not None:
                os.close(fd)


def file_digest(slot, name):
    fd = slot.open(name, os.O_RDONLY)
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(source.fileno())
        regular(before, name)
        digest = hashlib.sha256()
        while True:
            chunk = source.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
        after = os.fstat(source.fileno())
        current = slot.stat(name)
        if snapshot(before) != snapshot(after) or current is None \
                or snapshot(current) != snapshot(after):
            fail(f"校验期间文件发生变化: {name}")
        return after, digest.hexdigest()


def read_state(slot, name):
    fd = slot.open(name, os.O_RDONLY)
    with os.fdopen(fd, "rb") as source:
        st = os.fstat(source.fileno())
        regular(st, name)
        if st.st_size > MAX_STATE_BYTES:
            fail("部分文件状态超过大小限制。")
        state = decode_json(source.read(MAX_STATE_BYTES + 1), name)
    if not isinstance(state, dict):
        fail("部分文件状态必须是 JSON 对象。")
    return state


def looks_like_error(prefix):
    normalized = prefix.lstrip().lower()
    return (normalized.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))
            or normalized.startswith(b"version https://git-lfs.github.com/spec/v1"))


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https_url(newurl, "重定向下载地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HTTPTransport:
    def __init__(self):
        self.opener = urllib.request.build_opener(HTTPSRedirect())

    def probe(self, task, length, expected_prefix_sha256=None):
        end = length - 1
        request = urllib.request.Request(
            task.url,
            headers={"Range": f"bytes=0-{end}", "Accept-Encoding": "identity",
                     "User-Agent": "comfyui-model-manager/1"})
        try:
            with self.opener.open(request, timeout=30) as response:
                https_url(response.url, "实际下载地址")
                status = response.status
                content_type = response.headers.get("Content-Type", "").lower()
                if "text/html" in content_type:
                    fail("CNB 下载入口返回 HTML 页面。")
                if response.headers.get("Content-Encoding", "identity") != "identity":
                    fail("下载响应含内容编码，无法核实原始对象。")
                if status == 206:
                    expected = f"bytes 0-{end}/{task.size_bytes}"
                    if response.headers.get("Content-Range") != expected:
                        fail("CNB 范围响应与清单大小或请求区间不一致。")
                    if response.headers.get("Content-Length") not in (None, str(length)):
                        fail("CNB 范围响应长度不正确。")
                elif status == 200:
                    if expected_prefix_sha256 is not None:
                        fail("远端不支持安全的范围续传，保留部分文件并停止。")
                    if response.headers.get("Content-Length") != str(task.size_bytes):
                        fail("下载响应未提供与清单一致的完整大小。")
                else:
                    fail(f"CNB 下载入口返回 HTTP {status}。")
                digest, remaining, first = hashlib.sha256(), length, b""
                while remaining:
                    chunk = response.read(min(CHUNK, remaining))
                    if not chunk:
                        fail("CNB 响应提前结束。")
                    if not first:
                        first = chunk[:4096]
                    digest.update(chunk)
                    remaining -= len(chunk)
                if looks_like_error(first):
                    fail("CNB 下载入口返回 HTML 错误页或 Git LFS 指针。")
                if expected_prefix_sha256 is not None \
                        and digest.hexdigest() != expected_prefix_sha256:
                    fail("本地部分文件不是当前 CNB 对象的正确前缀，禁止拼接。")
        except (urllib.error.URLError, OSError) as exc:
            fail(f"CNB 下载入口核实失败: {exc}")

    def _wget(self, task, output_fd, offset=0):
        if not shutil.which("wget"):
            fail("未找到 GNU wget。", stage="execute")
        command = ["wget", "--no-config", "--tries=1", "--timeout=30",
                   "--max-redirect=10", "--no-netrc", "--https-only",
                   "--header=Accept-Encoding: identity",
                   "--output-document", "-"]
        if offset:
            command.append(f"--header=Range: bytes={offset}-")
        command.extend(["--", task.url])
        with tempfile.TemporaryFile() as log:
            process = subprocess.Popen(command, stdout=output_fd, stderr=log)
            try:
                code = process.wait()
            except BaseException:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise
            if code:
                # Do not echo wget logs: redirected URLs can contain signed secrets.
                fail(f"wget 单次下载失败，退出码 {code}；未自动重试。", stage="execute")

    @staticmethod
    def _combined_digest(part_fd, segment_fd):
        digest = hashlib.sha256()
        for fd in (part_fd, segment_fd):
            os.lseek(fd, 0, os.SEEK_SET)
            while True:
                chunk = os.read(fd, CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def transfer(self, task, fd, resume, slot=None):
        if not resume:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            self._wget(task, fd)
            return

        if slot is None:
            fail("安全续传缺少已打开的目标目录。", stage="execute")
        # Never let wget append directly to the verified prefix. Download the
        # remainder to an unlinked file in the model filesystem, validate the
        # combined object, and only then append it to the persistent .part.
        segment_name = task.filename + ".segment." + os.urandom(8).hex()
        segment_fd = slot.open(segment_name, os.O_RDWR | os.O_CREAT | os.O_EXCL)
        slot.unlink(segment_name)
        try:
            self._wget(task, segment_fd, task.partial_size)
            segment_size = os.fstat(segment_fd).st_size
            expected = task.size_bytes - task.partial_size
            if segment_size != expected:
                fail("续传响应大小不等于远端对象剩余长度；原部分文件保持不变。",
                     stage="execute")
            os.lseek(segment_fd, 0, os.SEEK_SET)
            if looks_like_error(os.read(segment_fd, 4096)):
                fail("续传响应是 HTML 或 Git LFS 指针；原部分文件保持不变。",
                     stage="execute")
            if self._combined_digest(fd, segment_fd) != task.sha256:
                fail("续传组合内容的 SHA-256 不匹配；原部分文件保持不变。",
                     stage="execute")
            os.lseek(fd, 0, os.SEEK_END)
            os.lseek(segment_fd, 0, os.SEEK_SET)
            while True:
                chunk = os.read(segment_fd, CHUNK)
                if not chunk:
                    break
                view = memoryview(chunk)
                while view:
                    written = os.write(fd, view)
                    if written <= 0:
                        fail("追加续传内容时写入失败。", stage="execute")
                    view = view[written:]
            os.fsync(fd)
        finally:
            os.close(segment_fd)


def preflight(root, tasks, operation, transport):
    for task in tasks:
        try:
            with root.parent(task.directory) as slot:
                names = (task.filename, task.filename + ".part", task.filename + STATE_SUFFIX)
                current = {name: slot.stat(name) if slot else None for name in names}
                for name, st in current.items():
                    if st is not None:
                        regular(st, name)
                task.snapshots = {name: snapshot(st) if st else None
                                  for name, st in current.items()}
                target, partial, state_file = (current[name] for name in names)
                if operation == "delete":
                    if target is None:
                        fail("删除目标不存在。")
                    task.mode = "delete"
                    continue
                if target is not None:
                    if partial is not None or state_file is not None:
                        fail("正式文件与部分文件或状态同时存在，必须先人工核实。")
                    st, sha = file_digest(slot, task.filename)
                    if st.st_size != task.size_bytes or sha != task.sha256:
                        fail("已有模型的大小或 SHA-256 校验失败；保留原文件。")
                    task.mode = "skip"
                elif partial is not None:
                    if state_file is None:
                        fail("部分文件缺少可核实的状态，禁止自动续传。")
                    state = read_state(slot, names[2])
                    st, sha = file_digest(slot, names[1])
                    if (state.get("schema_version") != 1
                            or state.get("identity") != task.identity()
                            or type(state.get("part_size")) is not int
                            or state.get("part_size") != st.st_size
                            or state.get("part_sha256") != sha):
                        fail("部分文件状态、内容或远端对象身份不一致。")
                    if st.st_size > task.size_bytes:
                        fail("部分文件比预期完整模型更大。")
                    task.partial_size, task.partial_sha256 = st.st_size, sha
                    task.mode = "resume"
                    if st.st_size == task.size_bytes:
                        if sha != task.sha256:
                            fail("完整大小的部分文件 SHA-256 不匹配。")
                        task.mode = "finalize"
                elif state_file is not None:
                    fail("状态文件存在但对应部分文件缺失。")
                else:
                    task.mode = "new"
            if operation == "download":
                resume = task.mode == "resume" and task.partial_size > 0
                transport.probe(task, task.partial_size if resume else min(4096, task.size_bytes),
                                task.partial_sha256 if resume else None)
        except BatchError as exc:
            if exc.item is None:
                exc.item = task.describe()
            raise
        except OSError as exc:
            fail(f"本地路径或文件预检失败: {exc}", item=task.describe())


def assert_unchanged(slot, task):
    for name, before in task.snapshots.items():
        st = slot.stat(name)
        if (snapshot(st) if st else None) != before:
            fail(f"预检后文件状态改变，停止操作: {name}", stage="execute")


def save_state(slot, task):
    name = task.filename + ".part"
    st, sha = file_digest(slot, name)
    content = {"schema_version": 1, "identity": task.identity(),
               "part_size": st.st_size, "part_sha256": sha}
    data = (json.dumps(content, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    state_name = task.filename + STATE_SUFFIX
    temp_name = state_name + "." + os.urandom(8).hex() + ".tmp"
    fd = slot.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        existing = slot.stat(state_name)
        if existing is not None:
            regular(existing, state_name)
        slot.replace(temp_name, state_name)
        slot.sync()
    except BaseException:
        if slot.stat(temp_name) is not None:
            slot.unlink(temp_name)
        raise


def finalize(slot, task, fd=None):
    st, sha = file_digest(slot, task.filename + ".part")
    if fd is not None and snapshot(st) != snapshot(os.fstat(fd)):
        fail("部分文件路径发生替换。", stage="execute")
    if st.st_size != task.size_bytes or sha != task.sha256:
        fail("下载结果大小或 SHA-256 校验失败，保留 .part 和状态。", stage="execute")
    check_fd = fd if fd is not None else slot.open(task.filename + ".part", os.O_RDONLY)
    try:
        os.lseek(check_fd, 0, os.SEEK_SET)
        if looks_like_error(os.read(check_fd, 4096)):
            fail("下载结果是 HTML 或 Git LFS 指针。", stage="execute")
        if fd is not None:
            os.fsync(check_fd)
    finally:
        if fd is None:
            os.close(check_fd)
    # Atomic creation that refuses an existing target; never overwrite a model.
    slot.link(task.filename + ".part", task.filename)
    slot.unlink(task.filename + ".part")
    slot.unlink(task.filename + STATE_SUFFIX)
    slot.sync()


def execute_download(root, task, transport):
    if task.mode == "skip":
        with root.parent(task.directory) as slot:
            if slot is None:
                fail("已验证目标的父目录消失。", stage="execute")
            assert_unchanged(slot, task)
        return "verified_skipped"
    with root.parent(task.directory, create=True) as slot:
        assert_unchanged(slot, task)
        flags = os.O_RDWR
        if task.mode == "new":
            flags |= os.O_CREAT | os.O_EXCL
        fd = slot.open(task.filename + ".part", flags)
        try:
            regular(os.fstat(fd), task.filename + ".part")
            save_state(slot, task)
            if task.mode != "finalize":
                try:
                    transport.transfer(task, fd, task.partial_size > 0, slot)
                finally:
                    # A killed machine cannot update this ledger. On the next run
                    # the mismatch fails closed; never guess about unknown bytes.
                    save_state(slot, task)
            # Production mutations are Linux-only and retain the descriptor
            # through the hard-link finalization. The close-first branch makes
            # injected unit tests possible on Windows, where an open handle
            # cannot be hard-linked; the CLI never permits that mutation path.
            if not LOCK_SUPPORTED:
                os.close(fd)
                fd = None
            finalize(slot, task, fd)
        finally:
            if fd is not None:
                os.close(fd)
    return "downloaded"


def execute_delete(root, task):
    with root.parent(task.directory) as slot:
        if slot is None:
            fail("删除目标父目录消失。", stage="execute")
        assert_unchanged(slot, task)
        slot.unlink(task.filename)
        slot.sync()
    return "deleted"


def require_linux():
    if not LOCK_SUPPORTED:
        fail("实际下载和删除仅支持 Linux；当前系统可使用 --dry-run 进行只读预检。",
             fix="将 scripts 目录及正式清单复制到具有 Bash、Python 3、GNU wget 的 Linux 云端运行。")


def run_batch(operation, comfy_root, inputs, *, dry_run=False, transport=None):
    """Transport injection exists for tests; CLI exposes no URL-policy bypass."""
    report = {"operation": operation, "dry_run": dry_run, "status": "failed",
              "phase": "preflight", "counts": {"total": 0, "downloaded": 0,
              "verified_skipped": 0, "deleted": 0, "failed": 0, "not_executed": 0},
              "completed": [], "failure": None, "not_executed": [], "tasks": []}
    tasks, current, executing = [], None, False
    try:
        if operation not in ("download", "delete"):
            fail("操作必须是 download 或 delete。")
        tasks = load_tasks(inputs)
        report["counts"]["total"] = len(tasks)
        if not dry_run:
            require_linux()
            if operation == "download" and transport is None and not shutil.which("wget"):
                fail("Linux 环境缺少 GNU wget。")
        with SafeRoot(comfy_root) as root:
            selected_transport = transport if transport is not None else HTTPTransport()
            preflight(root, tasks, operation, selected_transport)
            report["tasks"] = [dict(task.describe(), action=task.mode) for task in tasks]
            if dry_run:
                report["status"], report["phase"] = "preview", "preflight"
                report["not_executed"] = [task.describe() for task in tasks]
                report["counts"]["not_executed"] = len(tasks)
                return report
            executing, report["phase"] = True, "execute"
            for current in tasks:
                try:
                    outcome = (execute_download(root, current, selected_transport)
                               if operation == "download" else execute_delete(root, current))
                except BatchError as exc:
                    exc.stage, exc.item = "execute", current.describe()
                    raise
                except OSError as exc:
                    fail(f"文件操作失败: {exc}", stage="execute", item=current.describe())
                report["completed"].append(dict(current.describe(), result=outcome))
                report["counts"][outcome] += 1
            report["status"], report["phase"] = "success", "complete"
    except (BatchError, OSError, KeyboardInterrupt) as exc:
        error = exc if isinstance(exc, BatchError) else BatchError(
            f"操作中断或系统错误: {exc}", stage="execute" if executing else "preflight",
            item=current.describe() if current else None)
        report["phase"] = error.stage
        report["failure"] = {"stage": error.stage, "item": error.item,
                             "reason": error.reason, "fix": error.fix,
                             "changes": "已完成项不会回滚；当前 .part/状态以及已创建目录会保留。"
                                        if executing else "只读预检失败，未创建模型目录或修改模型文件。"}
        report["counts"]["failed"] = 1
        completed = {entry["file"] for entry in report["completed"]}
        report["not_executed"] = [task.describe() for task in tasks
                                 if task.relative not in completed and task is not current]
        report["counts"]["not_executed"] = len(report["not_executed"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("download", "delete"))
    parser.add_argument("--comfy-root", required=True,
                        help="已存在的 ComfyUI 根目录，清单 directory 相对此目录")
    parser.add_argument("--dry-run", action="store_true",
                        help="全量只读预检；下载预览会联网核实入口，删除预览不联网")
    parser.add_argument("inputs", nargs="+", help="*.models.json 文件或递归扫描的清单目录")
    args = parser.parse_args(argv)
    report = run_batch(args.operation, args.comfy_root, args.inputs, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())

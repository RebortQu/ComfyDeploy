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
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field


HEX256 = re.compile(r"[0-9a-f]{64}\Z")
CNB_BLOB = re.compile(r"(/.+)/-/blob/([^/]+)/(.+)")
HF_FILE = re.compile(r"/([^/]+/[^/]+)/(?:resolve|blob)/([^/]+)/(.+)")
SUBDIRECTORY_KEY = re.compile(r"[\w-]+\Z")
SUBDIRECTORY_REFERENCE = re.compile(r"models/([^/${}]+)/\$\{([\w-]+)\}\Z")
ARIA2_SIZE = rb"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?(?:[KMG]i)?B"
ARIA2_PROGRESS = re.compile(
    rb"\[#[0-9a-f]{6} " + ARIA2_SIZE + rb"/" + ARIA2_SIZE
    + rb"(?:\([0-9]+%\))? CN:[0-9]+(?: DL:" + ARIA2_SIZE
    + rb")?(?: ETA:(?:[0-9]+[hms])+)?\]"
)
CHUNK = 1024 * 1024
MAX_MANIFEST_BYTES = 16 * CHUNK
MAX_STATE_BYTES = 64 * 1024
STATE_SUFFIX = ".part.state.json"
WORK_SUFFIX = ".aria2-work"
PAYLOAD = "payload"
CONTROL = PAYLOAD + ".aria2"
CHECKPOINT = "state.json"
SEED_TEMP = "seed.tmp"
CHECKPOINT_TEMP = CHECKPOINT + ".tmp"
WORK_TEMPS = (SEED_TEMP, CHECKPOINT_TEMP, CONTROL + "__temp")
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


def verification_timestamp(obj, key):
    value = text_field(obj, key)
    # Python 3.10 accepts millisecond or microsecond precision only.
    value = re.sub(r"(?<=\d{2}:\d{2}:\d{2})[.,]([0-9]+)(?=Z$|[+-])",
                   lambda fraction: "." + fraction[1][:6].ljust(6, "0"), value)
    try:
        timestamp = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if timestamp.utcoffset() is not None:
            return timestamp
    except ValueError:
        pass
    fail(f"{key} 必须是带时区的 ISO 8601 日期时间。")


def validate_entry_probe(probe, url, verified_at, size):
    if not isinstance(probe, dict):
        fail("缺少 CNB 下载入口的范围探测证据。")
    probed_at = verification_timestamp(probe, "checked_at")
    prefix_length = min(4096, size)
    if (probe.get("url") != url or type(probe.get("status")) is not int
            or probe["status"] != 206 or type(probe.get("bytes_read")) is not int
            or probe["bytes_read"] != prefix_length
            or probe.get("content_range") != f"bytes 0-{prefix_length - 1}/{size}"
            or "text/html" in text_field(probe, "content_type").lower()
            or probed_at > verified_at):
        fail("范围探测证据的地址、日期、HTTP 206 响应或字节数与清单不符。")


def relative_directory(value):
    if "\\" in value or ":" in value or value.startswith("/"):
        fail("directory 必须是相对于 ComfyUI 根目录的 POSIX 目录。")
    pieces = value.rstrip("/").split("/")
    if not pieces or any(p in ("", ".", "..") for p in pieces):
        fail("directory 不允许空段、. 或 ..。")
    return "/".join(pieces)


def subdirectory_settings(content):
    """Manifest-local, explicitly requested subdirectories; never infer names."""
    if "subdirectories" not in content:
        return {}
    settings = content["subdirectories"]
    if not isinstance(settings, dict) or not settings:
        fail("subdirectories 必须是非空的子目录键值对象；未指定子目录时请省略该字段。")
    result, values = {}, set()
    for key, value in settings.items():
        if not isinstance(key, str) or not SUBDIRECTORY_KEY.fullmatch(key):
            fail("subdirectories 的键名只允许字母、数字、下划线和连字符（支持中文）。")
        if (not isinstance(value, str) or not value.strip() or value != value.strip()
                or any(ord(c) < 32 for c in value) or "${" in value):
            fail(f"subdirectories.{key} 必须是非空的相对子目录，不允许控制字符或嵌套引用。")
        directory = relative_directory(value)
        if directory in values:
            fail("同一个子目录只能在 subdirectories 中设置一个键值对。")
        result[key] = directory
        values.add(directory)
    return result


def resolve_directory(entry, subdirectories):
    value = entry.get("directory")
    if isinstance(value, str) and "${" in value:
        # Read references as data. Do not use shell/environment interpolation,
        # and do not interpret user-selected names as placeholder words.
        if value != value.strip() or any(ord(c) < 32 for c in value):
            fail("directory 引用不允许首尾空白或控制字符。")
        directory = relative_directory(value)
        match = SUBDIRECTORY_REFERENCE.fullmatch(directory)
        if not match:
            fail("directory 的子目录引用必须为 models/<模型类别>/${键名}。")
        key = match[2]
        if key not in subdirectories:
            fail(f"directory 引用了未定义的子目录: {key}")
        return relative_directory(f"models/{match[1]}/{subdirectories[key]}")
    return relative_directory(text_field(entry, "directory"))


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
    work_snapshots: dict = field(default_factory=dict)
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

    @property
    def workspace_name(self):
        return self.filename + WORK_SUFFIX


def parse_task(entry, manifest, subdirectories=None):
    if not isinstance(entry, dict):
        fail("files 中的每个条目必须是对象。")
    component = text_field(entry, "component")
    filename = text_field(entry, "filename")
    if (filename in (".", "..") or any(c in filename for c in "/\\:")
            or filename.endswith((".part", STATE_SUFFIX, WORK_SUFFIX))):
        fail("filename 必须是单个文件名，不能含路径或使用内部部分文件后缀。")
    directory = resolve_directory(entry, subdirectories or {})
    precision = text_field(entry, "precision")
    if precision.lower() in ("unknown", "n/a", "未知"):
        fail("precision 未确定，不能执行正式清单。")
    sha = digest_field(entry, "sha256")
    size = entry.get("size_bytes")
    if type(size) is not int or size <= 0:
        fail("size_bytes 必须是来源核实得到的正整数。")
    url = text_field(entry, "url")
    parsed = https_url(url, "下载入口", cnb=True)
    match = re.fullmatch(r"(/.+)/-/lfs/([0-9a-f]{64})", parsed.path)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    if (not match or match.group(2) != sha or set(query) != {"name"}
            or len(query["name"]) != 1
            or pathlib.PurePosixPath(query["name"][0]).name != filename):
        fail("下载入口必须是与 sha256 一致的 CNB /-/lfs/<SHA256>?name=<文件名> 稳定入口。")
    verification = entry.get("source_verification")
    if not isinstance(verification, dict):
        fail("缺少 source_verification 对象。")
    original = text_field(verification, "original_url")
    original_parsed = https_url(original, "输入链接")
    page = https_url(text_field(verification, "cnb_file_url"), "CNB 文件页", cnb=True)
    page_match = CNB_BLOB.fullmatch(page.path)
    if (not page_match or page_match.group(1) != match.group(1)
            or urllib.parse.unquote(page_match.group(3).rsplit("/", 1)[-1]) != filename):
        fail("CNB 文件页必须对应下载入口所在仓库和条目的文件名。")
    verified_at = verification_timestamp(verification, "verified_at")
    evidence = verification.get("evidence")
    if not isinstance(evidence, dict):
        fail("source_verification.evidence 必须是对象。")
    method = evidence.get("method")
    if method not in ("sha256", "cnb-lfs-sha256"):
        fail("核实依据必须是 sha256 或 cnb-lfs-sha256。")
    if method == "cnb-lfs-sha256":
        if original_parsed.hostname == "huggingface.co":
            source_match = HF_FILE.fullmatch(original_parsed.path)
            if (not source_match or page_match.groups() !=
                    ("/ai-models/" + source_match[1], source_match[2], source_match[3])):
                fail("CNB 文件页必须和输入地址的仓库、ref 与路径匹配。")
        elif original_parsed.hostname != "cnb.cool":
            fail("cnb-lfs-sha256 适用于 CNB 输入或已核实的 Hugging Face 地址映射。")
        if original_parsed.hostname == "huggingface.co" or "entry_probe" in evidence:
            validate_entry_probe(evidence.get("entry_probe"), url, verified_at, size)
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
            subdirectories = subdirectory_settings(content)
            unused_subdirectories = set(subdirectories)
            for entry in files:
                task = parse_task(entry, manifest, subdirectories)
                reference = SUBDIRECTORY_REFERENCE.fullmatch(entry["directory"].rstrip("/"))
                if reference:
                    unused_subdirectories.discard(reference[2])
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
            if unused_subdirectories:
                fail("subdirectories 只应记录本清单实际引用的子目录，未引用: "
                     + ", ".join(sorted(unused_subdirectories)))
        except BatchError as exc:
            if exc.item is None:
                exc.item = {"manifest": str(manifest)}
            raise
    reserved = {}
    for task in tasks.values():
        for relative in (task.relative, task.relative + ".part", task.relative + STATE_SUFFIX,
                         task.relative + WORK_SUFFIX):
            if relative in reserved:
                fail("模型目标与另一个任务的内部文件发生冲突。", item=task.describe())
            reserved[relative] = task
    # Partial/state names may sort between a file and its descendants.
    for path in reserved:
        if any(str(parent) in reserved for parent in pathlib.PurePosixPath(path).parents):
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

    def names(self):
        return os.listdir(self.fd if self.fd is not None else self.path)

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

    def link(self, source, destination, *, from_slot=None):
        from_slot = from_slot or self
        if self.fd is not None:
            os.link(source, destination, src_dir_fd=from_slot.fd, dst_dir_fd=self.fd,
                    follow_symlinks=False)
        else:
            os.link(from_slot.path / source, self.path / destination)

    def rmdir(self, name):
        if self.fd is not None:
            os.rmdir(name, dir_fd=self.fd)
        else:
            (self.path / name).rmdir()

    @contextlib.contextmanager
    def workspace(self, name, create=False):
        path = self.path / name
        if create:
            if self.fd is not None:
                os.mkdir(name, 0o700, dir_fd=self.fd)
            else:
                path.mkdir()
        if self.fd is None:
            check_absolute_path(path)
            if not path.is_dir():
                fail("aria2 暂存路径不是目录。")
            yield Slot(path, None)
            return
        fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=self.fd)
        try:
            import fcntl
            st = os.fstat(fd)
            if st.st_uid != os.geteuid() or st.st_mode & 0o077:
                fail("aria2 暂存目录必须仅当前用户可访问。")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fail("aria2 暂存目录仍在使用中。")
            yield Slot(path, fd)
        finally:
            os.close(fd)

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


def ensure_aria2():
    executable = shutil.which("aria2c")
    if executable:
        return os.path.abspath(executable)
    installers = (
        ("apt-get", ("install", "-y", "aria2")),
        ("dnf", ("install", "-y", "aria2")),
        ("yum", ("install", "-y", "aria2")),
        ("apk", ("add", "--no-cache", "aria2")),
        ("zypper", ("--non-interactive", "install", "aria2")),
        ("pacman", ("-S", "--noconfirm", "--needed", "aria2")),
    )
    for manager, install in installers:
        program = shutil.which(manager)
        if program:
            break
    else:
        fail("未找到 aria2c 或可用的系统包管理器。", stage="execute",
             fix="在当前 Linux 环境安装 aria2，让 aria2c 位于 PATH 后重新运行。")
    prefix = []
    if os.geteuid() != 0:
        sudo = shutil.which("sudo")
        if not sudo:
            fail("安装 aria2 需要系统包管理权限，当前环境没有 sudo。", stage="execute",
                 fix="用有系统包管理权限的账号安装 aria2 后重新运行。")
        prefix = [sudo, "-n"]

    def run(*arguments):
        return subprocess.run([*prefix, program, *arguments], stdin=subprocess.DEVNULL,
                              stdout=sys.stderr).returncode

    update_code = run("update") if manager == "apt-get" else None
    if update_code:
        # Other repositories may still have usable indexes after a partial refresh.
        print(f"apt-get update 退出码 {update_code}，继续尝试用 APT 可用的索引安装 aria2。",
              file=sys.stderr)
    code = run(*install)
    if code:
        reason = f"{manager} 安装 aria2 失败，退出码 {code}。"
        if update_code is not None:
            reason = (f"apt-get 安装 aria2 失败（刷新索引退出码 {update_code}，"
                      f"安装退出码 {code}）。")
        fail(reason, stage="execute",
             fix="查看上方软件包管理器日志，检查软件源、网络和安装权限，安装 aria2 后重新运行。")
    executable = shutil.which("aria2c")
    if not executable:
        fail("安装完成后仍未在 PATH 中找到 aria2c。", stage="execute",
             fix="确认 aria2 安装位置已加入 PATH 后重新运行。")
    return os.path.abspath(executable)


class HTTPSRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https_url(newurl, "重定向下载地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def show_aria2_progress(lines):
    output = sys.stderr
    interactive = output.isatty()
    width = 0
    try:
        for line in lines:
            line = line.rstrip(b"\r\n")
            # Raw aria2 logs can contain signed CDN URLs. Allow only the progress fields.
            if not ARIA2_PROGRESS.fullmatch(line):
                continue
            progress = line.decode("ascii")
            if interactive:
                display = "\r" + progress.ljust(width)
                width = len(progress)
            else:
                display = progress + "\n"
            with contextlib.suppress(OSError):
                output.write(display)
                output.flush()
    finally:
        if width:
            with contextlib.suppress(OSError):
                output.write("\n")
                output.flush()


class HTTPTransport:
    def __init__(self):
        self.opener = urllib.request.build_opener(HTTPSRedirect())
        self.aria2 = None

    def probe(self, task, length, expected_prefix_sha256=None, *, require_range=False):
        return self.probe_entry(task.url, length, expected_size=task.size_bytes,
                                expected_prefix_sha256=expected_prefix_sha256,
                                require_range=require_range)

    def probe_entry(self, url, length=4096, *, expected_size=None, expected_prefix_sha256=None,
                    require_range=False):
        """Read a bounded prefix. Without a known size, require a Content-Range total."""
        https_url(url, "下载入口", cnb=True)
        end = length - 1
        request = urllib.request.Request(
            url,
            headers={"Range": f"bytes=0-{end}", "Accept-Encoding": "identity",
                     "User-Agent": "comfyui-model-batch/1"})
        try:
            with self.opener.open(request, timeout=30) as response:
                https_url(response.url, "实际下载地址")
                status = response.status
                content_type = response.headers.get("Content-Type", "").lower()
                if "text/html" in content_type:
                    fail("CNB 下载入口返回 HTML 页面。")
                if response.headers.get("Content-Encoding", "identity") != "identity":
                    fail("下载响应含内容编码，无法核实原始对象。")
                content_range = response.headers.get("Content-Range")
                if status == 206:
                    byte_range = re.fullmatch(r"bytes 0-([0-9]+)/([0-9]+)", content_range or "")
                    if not byte_range:
                        fail("CNB 范围响应缺少准确的 Content-Range 总大小。")
                    returned_end, size = map(int, byte_range.groups())
                    length = min(length, size)
                    if size <= 0 or returned_end != length - 1:
                        fail("CNB 范围响应与请求区间不一致。")
                    if expected_size is not None and size != expected_size:
                        fail("CNB 范围响应与清单大小或请求区间不一致。")
                    if response.headers.get("Content-Length") not in (None, str(length)):
                        fail("CNB 范围响应长度不正确。")
                elif status == 200:
                    if require_range or expected_prefix_sha256 is not None:
                        fail("远端不支持安全的范围续传，保留部分文件并停止。")
                    if expected_size is None:
                        fail("源核验需要 HTTP 206 和准确的 Content-Range 总大小。")
                    size = expected_size
                    if response.headers.get("Content-Length") != str(size):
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
                return {"status": status, "content_range": content_range, "size_bytes": size,
                        "content_type": content_type, "bytes_read": length}
        except urllib.error.HTTPError as exc:
            exc.close()
            fail(f"CNB 下载入口返回 HTTP {exc.code}。")
        except (urllib.error.URLError, OSError) as exc:
            if getattr(getattr(exc, "reason", exc), "winerror", None) == 10013:
                fail("当前终端建立 CNB HTTPS 连接时被拒绝（WinError 10013）。",
                     fix="在可以访问 CNB 文件服务及其 HTTPS 重定向的终端重跑核验。")
            fail(f"CNB 下载入口核实失败: {exc}")

    def transfer(self, task, workspace):
        command = [self.aria2 or ensure_aria2(), "--no-conf", "--no-netrc=true",
                   "--stderr=true", "--show-console-readout=true", "--summary-interval=0",
                   "--download-result=hide",
                   "--check-certificate=true", "--http-accept-gzip=false",
                   "--follow-torrent=false", "--follow-metalink=false",
                   "--max-tries=1", "--connect-timeout=30", "--timeout=30",
                   "--allow-overwrite=false", "--auto-file-renaming=false",
                   "--continue=true", "--always-resume=true", "--auto-save-interval=1",
                   "--file-allocation=none", "--split=4", "--max-connection-per-server=4",
                   "--min-split-size=4M", "--dir=.", f"--out={PAYLOAD}", "--", task.url]
        # aria2 needs path-based I/O for the payload and control file. Anchor its
        # working directory to the private Linux directory already opened above.
        process = subprocess.Popen(command, cwd=f"/proc/self/fd/{workspace.fd}",
                                   pass_fds=(workspace.fd,), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   start_new_session=True)
        # aria2 sees non-terminal stdout and emits newline-delimited readouts to stderr.
        with process.stderr:
            try:
                show_aria2_progress(process.stderr)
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
            fail(f"aria2c 下载失败，退出码 {code}。", stage="execute")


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
                workspace = slot.stat(task.workspace_name) if slot else None
                task.snapshots[task.workspace_name] = snapshot(workspace) if workspace else None
                if target is not None:
                    if partial is not None or state_file is not None or workspace is not None:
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
                if workspace is not None:
                    with slot.workspace(task.workspace_name) as staging:
                        inspect_workspace(staging, task)
            if operation == "download":
                if task.mode == "resume_aria2":
                    transport.probe(task, min(4096, task.size_bytes), require_range=True)
                else:
                    resume = task.mode == "resume" and task.partial_size > 0
                    transport.probe(task, task.partial_size if resume else min(4096, task.size_bytes),
                                    task.partial_sha256 if resume else None)
        except BatchError as exc:
            if exc.item is None:
                exc.item = task.describe()
            raise
        except OSError as exc:
            fail(f"本地路径或文件预检失败: {exc}", item=task.describe())


def assert_unchanged(slot, snapshots):
    for name, before in snapshots.items():
        st = slot.stat(name)
        if (snapshot(st) if st else None) != before:
            fail(f"预检后文件状态改变，停止操作: {name}", stage="execute")


def workspace_records(slot):
    records = {}
    for name in (PAYLOAD, CONTROL):
        if slot.stat(name) is not None:
            st, digest = file_digest(slot, name)
            records[name] = {"size_bytes": st.st_size, "sha256": digest}
    return records


def inspect_workspace(slot, task):
    names = (PAYLOAD, CONTROL, CHECKPOINT, *WORK_TEMPS)
    if set(slot.names()).difference(names):
        fail("aria2 暂存目录包含无法识别的文件。")
    task.work_snapshots = {}
    for name in names:
        st = slot.stat(name)
        if st is not None:
            regular(st, name)
        task.work_snapshots[name] = snapshot(st) if st else None
    records = workspace_records(slot)
    payload = records.get(PAYLOAD)
    complete = payload == {"size_bytes": task.size_bytes, "sha256": task.sha256}
    legacy = payload == {"size_bytes": task.partial_size, "sha256": task.partial_sha256}
    checked_without_control = CONTROL not in records and (complete or legacy)
    if task.work_snapshots[CHECKPOINT] is not None:
        state = read_state(slot, CHECKPOINT)
        if (state.get("schema_version") != 1 or state.get("identity") != task.identity()
                or (state.get("files") != records and not checked_without_control)):
            fail("aria2 暂存状态、内容或远端对象身份不一致。")
    elif records and not checked_without_control:
        fail("aria2 暂存文件缺少可核实的状态。")
    if CONTROL in records:
        if payload is None or payload["size_bytes"] > task.size_bytes:
            fail("aria2 控制文件缺少有效的暂存数据。")
        task.mode = "resume_aria2"
    elif payload and payload["size_bytes"]:
        if complete:
            task.mode = "finalize_aria2"
        elif not legacy:
            fail("aria2 暂存文件没有续传控制文件，且无法核实为旧的顺序下载前缀。")


def save_checkpoint(slot, task):
    content = {"schema_version": 1, "identity": task.identity(),
               "files": workspace_records(slot)}
    data = (json.dumps(content, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    temp_name = CHECKPOINT_TEMP
    fd = slot.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        existing = slot.stat(CHECKPOINT)
        if existing is not None:
            regular(existing, CHECKPOINT)
        slot.replace(temp_name, CHECKPOINT)
        slot.sync()
    except BaseException:
        if slot.stat(temp_name) is not None:
            slot.unlink(temp_name)
        raise


def seed_from_legacy(slot, task, legacy, work):
    with os.fdopen(slot.open(legacy, os.O_RDONLY), "rb") as source:
        with os.fdopen(work.open(SEED_TEMP, os.O_WRONLY | os.O_CREAT | os.O_EXCL), "wb") as target:
            shutil.copyfileobj(source, target, CHUNK)
            os.fsync(target.fileno())
    if file_digest(work, SEED_TEMP)[1] != task.partial_sha256:
        fail("复制旧的续传前缀后 SHA-256 不一致。", stage="execute")
    work.replace(SEED_TEMP, PAYLOAD)


def finalize(slot, task, source, name):
    fd = source.open(name, os.O_RDONLY)
    try:
        regular(os.fstat(fd), name)
        st, sha = file_digest(source, name)
        if snapshot(st) != snapshot(os.fstat(fd)):
            fail("部分文件路径发生替换。", stage="execute")
        if st.st_size != task.size_bytes or sha != task.sha256:
            fail("下载结果大小或 SHA-256 校验失败，保留暂存数据和状态。", stage="execute")
        if looks_like_error(os.read(fd, 4096)):
            fail("下载结果是 HTML 或 Git LFS 指针。", stage="execute")
        if LOCK_SUPPORTED:
            os.fchmod(fd, 0o600)
            os.fsync(fd)
            slot.link(name, task.filename, from_slot=source)
    finally:
        os.close(fd)
    if not LOCK_SUPPORTED:
        slot.link(name, task.filename, from_slot=source)
    source.unlink(name)
    source.sync()
    slot.sync()


def execute_download(root, task, transport):
    if task.mode == "skip":
        with root.parent(task.directory) as slot:
            if slot is None:
                fail("已验证目标的父目录消失。", stage="execute")
            assert_unchanged(slot, task.snapshots)
        return "verified_skipped"
    with root.parent(task.directory, create=True) as slot:
        assert_unchanged(slot, task.snapshots)
        legacy = task.filename + ".part"
        if task.mode == "finalize" and not task.work_snapshots:
            finalize(slot, task, slot, legacy)
        else:
            with slot.workspace(task.workspace_name, create=not task.work_snapshots) as work:
                assert_unchanged(work, task.work_snapshots)
                for name in WORK_TEMPS:
                    if task.work_snapshots.get(name) is not None:
                        work.unlink(name)
                if task.mode == "resume" and task.partial_size and work.stat(PAYLOAD) is None:
                    seed_from_legacy(slot, task, legacy, work)
                    save_checkpoint(work, task)
                elif not task.work_snapshots and task.mode != "finalize_aria2":
                    save_checkpoint(work, task)
                try:
                    if task.mode != "finalize_aria2":
                        transport.transfer(task, work)
                        if work.stat(CONTROL) is not None:
                            fail("aria2 仍有未完成的分段，保留暂存数据。", stage="execute")
                    finalize(slot, task, work, PAYLOAD)
                except BaseException:
                    if slot.stat(task.filename) is None:
                        save_checkpoint(work, task)
                    raise
                if work.stat(CHECKPOINT) is not None:
                    work.unlink(CHECKPOINT)
            slot.rmdir(task.workspace_name)
            if task.snapshots.get(legacy) is not None:
                slot.unlink(legacy)
        state = task.filename + STATE_SUFFIX
        if task.snapshots.get(state) is not None:
            slot.unlink(state)
        slot.sync()
    return "downloaded"


def execute_delete(root, task):
    with root.parent(task.directory) as slot:
        if slot is None:
            fail("删除目标父目录消失。", stage="execute")
        assert_unchanged(slot, task.snapshots)
        slot.unlink(task.filename)
        slot.sync()
    return "deleted"


def require_linux():
    if not LOCK_SUPPORTED:
        fail("实际下载和删除仅支持 Linux；当前系统可使用 --dry-run 进行只读预检。",
             fix="将 cloud-deploy 整个目录复制到 Linux 云端，从该目录运行部署脚本。")


def verify_sources(inputs):
    report = {"operation": "verify-sources", "status": "failed", "verified": []}
    current = None
    try:
        tasks = load_tasks(inputs)
        transport = HTTPTransport()
        for current in tasks:
            observation = transport.probe_entry(current.url)
            if observation["size_bytes"] != current.size_bytes:
                fail(f"CNB 对象为 {observation['size_bytes']} 字节，"
                     f"清单要求 {current.size_bytes} 字节。")
            report["verified"].append({
                "file": current.relative,
                "url": current.url,
                "sha256": current.sha256,
                **observation,
            })
    except (BatchError, OSError) as exc:
        report["failure"] = {
            "item": current.describe() if current else getattr(exc, "item", None),
            "reason": str(exc),
            "fix": getattr(exc, "fix", None),
        }
        return report
    report["status"] = "success"
    report["verified_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")
    return report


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
        with SafeRoot(comfy_root) as root:
            selected_transport = transport if transport is not None else HTTPTransport()
            preflight(root, tasks, operation, selected_transport)
            report["tasks"] = [dict(task.describe(), action=task.mode.partition("_")[0])
                               for task in tasks]
            if dry_run:
                report["status"], report["phase"] = "preview", "preflight"
                report["not_executed"] = [task.describe() for task in tasks]
                report["counts"]["not_executed"] = len(tasks)
                return report
            executing, report["phase"] = True, "execute"
            if operation == "download" and transport is None and any(
                    task.mode not in ("skip", "finalize_aria2")
                    and (task.mode != "finalize" or task.work_snapshots) for task in tasks):
                selected_transport.aria2 = ensure_aria2()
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
                              "changes": "已完成项不会回滚；暂存数据、状态以及已创建目录会保留。"
                                        if executing else "只读预检失败，未创建模型目录或修改模型文件。"}
        report["counts"]["failed"] = 1
        completed = {entry["file"] for entry in report["completed"]}
        report["not_executed"] = [task.describe() for task in tasks
                                 if task.relative not in completed and task is not current]
        report["counts"]["not_executed"] = len(report["not_executed"])
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("download", "delete", "verify-sources"))
    parser.add_argument("--comfy-root",
                        help="已存在的 ComfyUI 根目录，清单 directory 相对此目录")
    parser.add_argument("--dry-run", action="store_true",
                        help="全量只读预检；下载预览会联网核实入口，删除预览不联网")
    parser.add_argument("inputs", nargs="+", help="*.models.json 文件或递归扫描的清单目录")
    args = parser.parse_args(argv)
    if args.operation == "verify-sources":
        if args.comfy_root is not None or args.dry_run:
            parser.error("verify-sources 已是只读核验，无须 --comfy-root 或 --dry-run。")
        report = verify_sources(args.inputs)
    else:
        if args.comfy_root is None:
            parser.error("download 和 delete 需要 --comfy-root。")
        report = run_batch(args.operation, args.comfy_root, args.inputs, dry_run=args.dry_run)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())

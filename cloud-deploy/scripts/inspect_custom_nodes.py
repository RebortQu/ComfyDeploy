#!/usr/bin/env python3
"""Collect README text and dependency-file evidence from GitHub repositories in order."""

import argparse
import codecs
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from render_custom_nodes import normalize_repo_url


README_NAMES = (
    "readme.md", "readme.markdown", "readme.rst", "readme", "readme.txt",
    "readme.adoc", "readme.asciidoc", "readme.org", "readme.textile", "readme.rdoc",
)
REGULAR_MODES = {"100644", "100755"}


def git_output(*args, cwd=None, data=None):
    result = subprocess.run(
        ["git", *args], cwd=cwd, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(detail or f"git {args[0]} failed with exit code {result.returncode}")
    return result.stdout


def tree_entries(repo, tree):
    entries = {}
    for record in git_output("ls-tree", "-z", tree, cwd=repo).split(b"\0"):
        if record:
            metadata, filename = record.split(b"\t", 1)
            mode, _, oid = metadata.decode("ascii").split()
            entries[filename.decode("utf-8", errors="surrogateescape")] = (mode, oid)
    return entries


def readme_name(entries):
    # Prefer the project's main document, then a language-specific README.
    names = {name.casefold(): name for name in sorted(entries)}
    for name in README_NAMES:
        if name in names:
            return names[name]
    for lower, name in sorted(names.items()):
        if lower.startswith(("readme.", "readme_", "readme-")) and lower.endswith((".md", ".rst", ".txt")):
            return name
    return None


def regular_blob(repo, revision, path, entry):
    if not entry:
        return None
    mode, oid = entry
    if mode in REGULAR_MODES:
        return oid
    if mode == "120000":
        # Resolve the link in the captured commit. No filesystem checkout is involved.
        result = git_output("cat-file", "--batch-check=%(objectname) %(objecttype)",
                            "--follow-symlinks", "-z", cwd=repo,
                            data=f"{revision}:{path}\0".encode("utf-8")).splitlines()
        if len(result) == 1 and result[0].endswith(b" blob"):
            return result[0].split()[0].decode("ascii")
        raise ValueError(f"Cannot resolve {path} to a regular file in the reviewed commit")
    return None


def read_readme(repo, revision, root):
    for directory in ("", ".github", "docs"):
        entries = root
        if directory:
            if directory not in root or root[directory][0] != "040000":
                continue
            entries = tree_entries(repo, root[directory][1])
        name = readme_name(entries)
        if name:
            path = f"{directory}/{name}" if directory else name
            oid = regular_blob(repo, revision, path, entries[name])
            if not oid:
                raise ValueError(f"{path} is not a regular README file")
            raw = git_output("cat-file", "blob", oid, cwd=repo)
            encoding = "utf-16" if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)) else "utf-8-sig"
            try:
                return path, raw.decode(encoding)
            except UnicodeDecodeError as error:
                raise ValueError(f"Cannot decode {path} as {encoding}: {error}") from error
    return None, None


def inspect_repository(url):
    with tempfile.TemporaryDirectory(prefix="comfy-node-readme-") as temporary:
        repo = Path(temporary) / "repo"
        git_output("clone", "--quiet", "--depth=1", "--filter=blob:none", "--no-checkout", "--", url, str(repo))
        revision = git_output("rev-parse", "--verify", "HEAD^{commit}", cwd=repo).decode("ascii").strip()
        root = tree_entries(repo, revision)
        readme_path, readme = read_readme(repo, revision, root)
        requirements = regular_blob(repo, revision, "requirements.txt", root.get("requirements.txt"))
        return {
            "url": url, "revision": revision, "readme_path": readme_path, "readme": readme,
            "root_requirements": requirements is not None,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("urls", metavar="URL", nargs="+", help="HTTPS GitHub repository URL, in review order")
    args = parser.parse_args()
    records = []
    for url in args.urls:
        try:
            records.append(inspect_repository(normalize_repo_url(url)))
        except (OSError, RuntimeError, ValueError) as error:
            parser.exit(1, f"{parser.prog}: repository {len(records) + 1}: {error}\n")
    sys.stdout.buffer.write((json.dumps(records, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()

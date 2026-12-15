#!/usr/bin/env python3
"""Render a Bash installer from an ordered plan of reviewed ComfyUI repositories."""

import argparse
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from model_batch import BatchError, decode_json, load_tasks


GITHUB_REPO = re.compile(r"https://github\.com/([a-z0-9-]+)/([a-z0-9_.-]+)/?", re.ASCII | re.I)
SCRIPT_HEADER = r'''#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || ! -d "$1" ]]; then
    printf 'Usage: bash %s EXISTING_COMFYUI_ROOT\n' "$0" >&2
    exit 1
fi

DEPLOY_ROOT="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
COMFY_ROOT="$(CDPATH= cd -- "$1" && pwd -P)"
COMFYUI_PYTHON="${COMFYUI_PYTHON:-python3}"

clone_plugin() {
    local url="$1" target="$2" revision="${3:-}" origin repo_root
    if [[ ! -e "$target" && ! -L "$target" ]]; then
        if [[ -n "$revision" ]]; then
            git clone --no-checkout -- "$url" "$target"
            git -C "$target" checkout --detach "$revision"
        else
            git clone -- "$url" "$target"
        fi
        return
    fi

    if [[ -d "$target" && ! -L "$target" ]] &&
       repo_root="$(git -C "$target" rev-parse --is-inside-work-tree --show-prefix 2>/dev/null)" &&
       [[ "$repo_root" == true ]] &&
       origin="$(git -C "$target" config --local --get remote.origin.url 2>/dev/null)"; then
        origin="${origin%/}"
        if [[ "${origin%.git}" == "${url%.git}" ]]; then
            if [[ -z "$revision" || "$(git -C "$target" rev-parse HEAD)" == "$revision" ]]; then
                return 0
            fi
            printf 'Existing plugin at %s must be at reviewed commit %s\n' "$target" "$revision" >&2
            return 1
        fi
    fi
    printf 'Plugin directory already exists with a different checkout: %s\n' "$target" >&2
    return 1
}
'''

MODEL_DOWNLOAD = r'''download_models() {
    bash "$DEPLOY_ROOT/scripts/download.sh" --dry-run --comfy-root "$COMFY_ROOT" "$@"
    bash "$DEPLOY_ROOT/scripts/download.sh" --comfy-root "$COMFY_ROOT" "$@"
}
'''


def valid_name(value, suffix=""):
    return (
        isinstance(value, str) and value and value == value.strip()
        and not value.endswith(".") and value.lower() != ".git" and value.endswith(suffix)
        and not any(char in '/\\<>:"|?*' or ord(char) < 32 for char in value)
    )


def normalize_repo_url(value):
    if isinstance(value, str):
        value = value.partition("#")[0].removesuffix("?tab=readme-ov-file")
    match = GITHUB_REPO.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("Expected an HTTPS GitHub repository URL.")
    owner, repo = match.groups()
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    if not valid_name(repo):
        raise ValueError("Invalid GitHub repository name.")
    return f"https://github.com/{owner}/{repo}.git"


def install_steps(plugin):
    steps = plugin.get("steps")
    requirements = plugin.get("root_requirements", False)
    if type(requirements) is not bool:
        raise ValueError("root_requirements must be a boolean.")
    if "steps" not in plugin or (steps is not None and not isinstance(steps, list)):
        raise ValueError("Use an array for README installation steps, or null for the fallback.")
    if steps is not None:
        if "fallback_models" in plugin:
            raise ValueError("For explicit installation steps, place the models step in the array.")
        return steps

    steps = []
    if requirements:
        steps.append({"run": '"$COMFYUI_PYTHON" -m pip install -r requirements.txt'})
    if "fallback_models" in plugin:
        steps.append({"models": plugin["fallback_models"]})
    return steps


def render_step(step, model_dir, manifest_paths):
    if isinstance(step, dict) and step.keys() == {"run"}:
        command = step["run"]
        if isinstance(command, str) and command.strip() and "\0" not in command:
            # Keep multiline Bash, including here-document terminators, flush left.
            return command.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    if isinstance(step, dict) and step.keys() == {"models"}:
        names = step["models"]
        if isinstance(names, list) and names and all(valid_name(n, ".models.json") for n in names):
            arguments = []
            for name in names:
                manifest = model_dir / name
                if not manifest.is_file():
                    raise ValueError(f"Model manifest does not exist or is not a file: {manifest}")
                manifest_paths.add(manifest)
                arguments.append('"$DEPLOY_ROOT/artifacts/model-info/"' + shlex.quote(name))
            return "    download_models " + " ".join(arguments)
    raise ValueError("Each step needs a Bash command or a nonempty list of model manifest filenames.")


def render_install_script(plan, model_dir):
    if not isinstance(plan, list) or not plan:
        raise ValueError("The plan must be a non-empty JSON array of repositories.")

    repositories = []
    seen_dirs = set()
    manifests = set()
    for index, plugin in enumerate(plan, start=1):
        try:
            if not isinstance(plugin, dict):
                raise ValueError("Expected a repository object.")
            url = normalize_repo_url(plugin.get("url"))
            directory = plugin.get("directory", url.rsplit("/", 1)[1][:-4])
            if not valid_name(directory) or directory.casefold() in seen_dirs:
                raise ValueError(f"Invalid or duplicate checkout directory: {directory!r}")
            seen_dirs.add(directory.casefold())
            target = '"$COMFY_ROOT/custom_nodes/"' + shlex.quote(directory)
            clone = f"clone_plugin {shlex.quote(url)} {target}"
            if "revision" in plugin:
                revision = plugin["revision"]
                if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
                    raise ValueError("revision must be a full Git commit SHA.")
                clone += " " + revision.lower()

            lines = [clone]
            steps = install_steps(plugin)
            if steps:
                lines.extend(["(", f"    cd -- {target}"])
                lines.extend(render_step(step, model_dir, manifests) for step in steps)
                lines.append(")")
            repositories.append("\n".join(lines))
        except ValueError as exc:
            raise ValueError(f"Repository {index}: {exc}") from exc

    sections = [SCRIPT_HEADER.rstrip()]
    if manifests:
        load_tasks(manifests)
        sections.append(MODEL_DOWNLOAD.rstrip())
    sections.append('mkdir -p -- "$COMFY_ROOT/custom_nodes"')
    return "\n\n".join(sections + repositories) + "\n"


def write_script(path, script):
    # Check the reviewed shell snippets before replacing a previously working installer.
    bash = shutil.which("bash")
    if os.name == "nt":
        git = shutil.which("git")
        if git:
            git_bash = pathlib.Path(git).resolve().parents[1] / "bin" / "bash.exe"
            if git_bash.is_file():
                bash = str(git_bash)
    data = script.encode("utf-8")
    if bash:
        result = subprocess.run([bash, "-n"], input=data)
        if result.returncode:
            raise ValueError("Generated installer failed the Bash syntax check.")
    else:
        print("Bash is unavailable for the syntax check. Run bash -n before deployment.", file=sys.stderr)

    path.parent.mkdir(parents=True, exist_ok=True)
    staged = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with staged:
            staged.write(data)
        os.replace(staged.name, path)
    finally:
        pathlib.Path(staged.name).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=pathlib.Path, help="UTF-8 JSON plan based on reviewed READMEs")
    parser.add_argument("script_name", help="name of the .sh file to write in cloud-deploy/artifacts/custom_nodes")
    args = parser.parse_args()
    artifacts = pathlib.Path(__file__).resolve().parents[1] / "artifacts"
    try:
        if not valid_name(args.script_name, ".sh") or pathlib.PureWindowsPath(args.script_name).is_reserved():
            raise ValueError("Choose a .sh filename without a directory path.")
        plan = decode_json(args.plan.read_bytes(), str(args.plan))
        script = render_install_script(plan, artifacts / "model-info")
        output = artifacts / "custom_nodes" / args.script_name
        write_script(output, script)
    except (BatchError, OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")
    print(output)


if __name__ == "__main__":
    main()

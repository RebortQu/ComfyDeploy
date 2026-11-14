#!/usr/bin/env bash
set -euo pipefail

TEST_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(CDPATH= cd -- "$TEST_DIR/.." && pwd)"

if [[ "$(uname -s)" != "Linux" ]]; then
  printf '%s\n' 'ERROR: this validation must run on Linux.' >&2
  exit 1
fi
command -v python3 >/dev/null
command -v wget >/dev/null

export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s "$TEST_DIR" -p 'test_*.py' -v

python3 - "$PROJECT_ROOT" <<'PY'
import hashlib
import importlib.util
import os
import pathlib
import sys
import tempfile

root = pathlib.Path(sys.argv[1])
module_path = root / "skills" / "comfyui-model-manager" / "scripts" / "model_batch.py"
spec = importlib.util.spec_from_file_location("model_batch_linux_validation", module_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

url = "https://cnb.cool/looc/git-cnb/-/git/raw/c30e7f568f201babc49b49f6274c5e3721d32e4c/README.md"
expected_size = 4102
expected_sha = "66a42a4f7207b7b9331f142d0163570d4741bbcd17a6a8aca88aed1008c7f465"
task = module.Task(
    component="linux_validation",
    filename="git-cnb-README.md",
    directory="models/test",
    url=url,
    sha256=expected_sha,
    size_bytes=expected_size,
    precision="not-applicable",
)

with tempfile.TemporaryDirectory(prefix="comfyui-model-manager-") as temp:
    output = pathlib.Path(temp) / task.filename
    fd = os.open(output, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        module.HTTPTransport().transfer(task, fd, False)
        os.fsync(fd)
    finally:
        os.close(fd)
    data = output.read_bytes()
    if len(data) != expected_size or hashlib.sha256(data).hexdigest() != expected_sha:
        raise SystemExit("GNU wget integration content verification failed")

print("Linux unit behavior and GNU wget integration passed.")
PY

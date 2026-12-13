#!/usr/bin/env bash
set -euo pipefail

TEST_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_ROOT="$(CDPATH= cd -- "$TEST_DIR/.." && pwd)"

if [[ "$(uname -s)" != "Linux" ]]; then
  printf '%s\n' 'ERROR: this validation must run on Linux.' >&2
  exit 1
fi
command -v python3 >/dev/null

export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s "$TEST_DIR" -p 'test_*.py' -v

python3 - "$DEPLOY_ROOT" <<'PY'
import hashlib
import importlib.util
import pathlib
import sys
import tempfile

root = pathlib.Path(sys.argv[1])
module_path = root / "scripts" / "model_batch.py"
spec = importlib.util.spec_from_file_location("model_batch_linux_validation", module_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
transport = module.HTTPTransport()
transport.aria2 = module.ensure_aria2()

# Fixed public sample used for CNB download validation.
url = ("https://cnb.cool/ai-models/Comfy-Org/Qwen-Image-2.1/-/git/raw/"
       "3e28b049dd0b58415778da6b481dc5556d4ef5e1/.gitattributes")
expected_size = 1519
expected_sha = "11ad7efa24975ee4b0c3c3a38ed18737f0658a5f75a0a96787b576a78a023361"
task = module.Task(
    component="linux_validation",
    filename=".gitattributes",
    directory="models/test",
    url=url,
    sha256=expected_sha,
    size_bytes=expected_size,
    precision="not-applicable",
)

with tempfile.TemporaryDirectory(prefix="comfyui-model-validation-") as temp:
    with module.SafeRoot(temp) as comfy_root:
        module.execute_download(comfy_root, task, transport)
    data = (pathlib.Path(temp) / task.relative).read_bytes()
    if len(data) != expected_size or hashlib.sha256(data).hexdigest() != expected_sha:
        raise SystemExit("aria2c integration content verification failed")

print("Linux unit behavior and aria2c integration passed.")
PY

#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 1 || ! -d "$1" ]]; then
    printf 'Usage: bash %s EXISTING_COMFYUI_ROOT\n' "$0" >&2
    exit 1
fi

DEPLOY_ROOT="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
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

mkdir -p -- "$COMFY_ROOT/custom_nodes"

clone_plugin https://github.com/cardenluo/ComfyUI-Apt_Preset.git "$COMFY_ROOT/custom_nodes/"ComfyUI-Apt_Preset b1b978ef157ee19e450143ef1fd802e1197dd247
(
    cd -- "$COMFY_ROOT/custom_nodes/"ComfyUI-Apt_Preset
# Base plugin installation; model assets for individual optional nodes are separate.
"$COMFYUI_PYTHON" -m pip install -r requirements.txt
printf '%s\n' 'ComfyUI-Apt_Preset 基础安装完成，请重启 ComfyUI。' 'Ollama、人脸/服装/人体分割节点的模型需另行配置。'
)

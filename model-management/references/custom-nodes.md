# 根据 GitHub 仓库生成插件安装脚本

一次请求生成一个 Bash 脚本，保存到 `cloud-deploy/artifacts/custom_nodes/`。用户提供多个仓库时，按链接顺序审阅，并让脚本按同一顺序安装。Windows 本地生成和检查交付文件，Linux（云端）执行安装。

## 审阅每个仓库

用户只需提供仓库链接。助手在项目根目录按原顺序传入这些链接，下面用两个示例地址表示。

```powershell
python -X utf8 -B cloud-deploy/scripts/inspect_custom_nodes.py https://github.com/example-owner/first-node https://github.com/example-owner/second-node
```

1. 逐个阅读工具返回的 README 全文，查看 Linux 手动安装、依赖和模型章节。用同一提交的 `url`、`revision`、`readme_path` 和 `root_requirements` 对照仓库、README 和顶层依赖文件。安装细节若在 README 链接的官方文档或仓库脚本里，继续阅读相应内容。读取失败时报告仓库和原因。
2. 生成的脚本使用 `git clone`，将仓库克隆到运行时 ComfyUI 根目录的 `custom_nodes/<插件目录>`。保留 README 指定的目录名。若文档要求递归克隆，在克隆后加入 `git submodule update --init --recursive`。后续相对路径命令在 README 指定的目录执行。
3. 按下表选择依赖步骤。README 有适用于当前环境的多种方案时，采用与 Git 克隆相配套的 Linux 安装方式。

| 仓库情况 | 安装脚本中的依赖步骤 |
| --- | --- |
| README 给出安装步骤或依赖说明 | 按 README 指定的命令、版本和执行顺序编写。README 只要求克隆时，完成克隆即可。 |
| README 没有安装或依赖说明，仓库顶层有 `requirements.txt` | 在已克隆的插件目录中运行 `"$COMFYUI_PYTHON" -m pip install -r requirements.txt`。 |
| README 没有安装或依赖说明，仓库顶层也没有 `requirements.txt` | 跳过依赖步骤。 |

## README 要求安装模型时

1. 根据 README 确定安装所需的模型文件、精度和插件实际读取的目录。若路径相对于插件目录，例如 `weights/`，清单的 `directory` 应为 `custom_nodes/<插件目录>/weights`。若 README 指向 `ComfyUI/models/...`，填写相对于 ComfyUI 根目录的 `models/...`。
2. 按[精度与来源](precision-and-sources.md)、[CNB 来源规程](cnb.md)和[清单格式](manifest-format.md)核实模型。整批仓库的安装要求及全部必需组件均已核实后，在 `cloud-deploy/artifacts/model-info/` 生成并校验正式 `*.models.json`。缺少必需模型、来源证据或目标位置时说明具体缺项，保留原正式清单和安装脚本。
3. 用项目的 `scripts/download.sh` 实现 README 中安装模型的步骤。传入本次插件对应的清单文件和运行时的 `--comfy-root`，先执行 `--dry-run`，通过后再执行下载。模型必须在依赖它的后续命令之前就位。若 README 的另一条安装命令也会下载相同权重，先检查其实现，保留所需的非模型操作，避免重复下载。插件无需安装模型时，跳过清单和下载命令。

## 生成脚本

助手把已核实的步骤整理为临时 UTF-8 JSON 数组，每个元素对应一个仓库，顺序与输入一致。

| 字段 | 内容 |
| --- | --- |
| `url`、`revision` | 使用上一步返回的 GitHub 仓库链接，建议同时填入返回的 40 位提交号，使安装版本与审阅版本一致。 |
| `directory` | 可选。README 指定的单层插件目录名，默认用仓库名。 |
| `steps` | README 有安装或依赖说明时，按顺序填写 `{"run": "Bash 命令"}` 或 `{"models": ["清单名.models.json"]}`。只要求克隆时填 `[]`。没有插件安装或依赖说明时填 `null`。 |
| `root_requirements` | 复制检查结果中的布尔值。仅当 `steps` 为 `null` 且值为 `true` 时，脚本自动安装顶层 `requirements.txt`。 |
| `fallback_models` | 仅当 `steps` 为 `null` 且 README 要求安装模型时填写。值为正式清单文件名数组，模型下载安排在依赖回退步骤之后。 |

在 `run` 中用 `"$COMFYUI_PYTHON"` 调用 ComfyUI 的解释器。用 `"$COMFY_ROOT"` 访问 ComfyUI 根目录。一个插件的步骤在其克隆目录内开始执行。

```powershell
python -X utf8 -B cloud-deploy/scripts/render_custom_nodes.py plugin-plan.json install-my-nodes.sh
```

生成器校验引用的正式模型清单，并在找到 Bash 时先运行语法检查，再将 LF 换行的脚本写入 `cloud-deploy/artifacts/custom_nodes/install-my-nodes.sh`。本地缺少 Bash 时，在云端执行 `bash -n artifacts/custom_nodes/install-my-nodes.sh` 检查语法。按仓库顺序向用户说明依赖步骤的依据、模型清单和目标路径。

## 在 Linux（云端） 安装

按[云端用法](cloud-usage.md)上传整个 `cloud-deploy/` 并完成首次验收。运行安装脚本时传入目标机器上已存在的 ComfyUI 根目录。默认解释器是 `python3`，使用虚拟环境时指定 ComfyUI 的 Python 绝对路径。

```bash
cd /workspace/cloud-deploy
COMFYUI_PYTHON=/workspace/ComfyUI/.venv/bin/python \
  bash artifacts/custom_nodes/install-my-nodes.sh /workspace/ComfyUI
```

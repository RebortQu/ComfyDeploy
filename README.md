# ComfyDeploy
用Codex进行ComfyUI 模型管理与自定义节点部署工具集。在 Windows 本地整理模型清单、生成安装脚本，在 Linux （云端）上下载、删除模型和安装自定义节点以及节点相关模型。huggingface模型自动替换成国内已搬运模型下载地址，无需科学上网。

## 目录结构

```text
cloud-deploy/
├── artifacts/      独立 Git 仓库
│   ├── model-info/ 模型清单（*.models.json）
│   └── custom_nodes/ 自定义节点安装脚本
├── scripts/        模型下载、删除与清单辅助工具
└── tests/          测试文件

cloud-deploy-release/  Windows 生成到Linux(云端)发布副本
export-cloud-deploy.bat  生成发布到Linux云(端发)的版本
model-management/       项目操作指南和参考文档
AGENTS.md               AI 助手的项目工作约定
```

## 克隆并创建 Codex 项目

### 1. 克隆仓库

在准备存放项目的目录打开 PowerShell，从本仓库页面复制克隆地址，替换命令中的 `仓库克隆地址`：

```powershell
git clone https://github.com/RebortQu/ComfyDeploy
```

项目根目录的 Git 仓库管理项目代码和文档。`cloud-deploy/artifacts/` 可以单独建 Git 仓库，管理模型清单和节点安装脚本的版本。两个仓库各自有分支和提交记录。

首次使用产物版本管理时，在 `cloud-deploy/artifacts/` 中运行 `git init`。也可以直接从项目根目录运行下面的命令。

```powershell
git init cloud-deploy/artifacts
```

如果已有产物仓库，可以将它检出到这个目录，继续使用原来的产物和提交记录。

### 2. 在 Codex 中创建项目

1. 打开桌面端并登录，进入 Codex。
2. 在项目列表中添加项目，选择刚克隆的 `ComfyDeploy` 根目录。

## 根据案例生成模型清单

在本项目中向 AI 助手提供模型资料、所需精度和目标位置，生成的模型清单保存到 `cloud-deploy/artifacts/model-info/`。

### 案例一：复制ComfyUI官方工作流的模型信息

向Codex输入：

~~~text
- [qwen_image_2.1_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_bf16.safetensors) (13.25 GB)
- [qwen_image_2.1_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_int8_convrot.safetensors) (6.76 GB)

**text_encoders**

- [qwen3vl_8b_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_bf16.safetensors) (16.33 GB)
- [qwen3vl_8b_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors) (8.71 GB) 
- [qwen3.5_9b_qwen_image_2.1_pe_i2i.int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3.5_9b_qwen_image_2.1_pe_i2i.int8_convrot.safetensors) (8.82 GB)

**vae**

- [qwen_image_2.1_vae_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/vae/qwen_image_2.1_vae_bf16.safetensors) (644.2 MB)


## Model Storage Location


📂 ComfyUI/
├── 📂 models/
│   ├── 📂 diffusion_models/
│   │   ├── qwen_image_2.1_bf16.safetensors
│   │   └── qwen_image_2.1_int8_convrot.safetensors
│   ├── 📂 text_encoders/
│   │   ├── qwen3vl_8b_bf16.safetensors
│   │   ├── qwen3vl_8b_int8_convrot.safetensors
│   │   └── qwen3.5_9b_qwen_image_2.1_pe_i2i.int8_convrot.safetensors
│   └── 📂 vae/
│       └── qwen_image_2.1_vae_bf16.safetensors

~~~

在cloud-deploy/artifacts/model-info/目录生成qwen-image-2.1.models.json)，包含以下三个 BF16 模型文件：

| 组件 | 文件名 | 目标目录 |
| --- | --- | --- |
| 扩散模型 | `qwen_image_2.1_bf16.safetensors` | `models/diffusion_models/` |
| 文本编码器 | `qwen3vl_8b_bf16.safetensors` | `models/text_encoders/` |
| VAE | `qwen_image_2.1_vae_bf16.safetensors` | `models/vae/` |


### 案例二：SAM 3.1 Multiplex FP16


向Codex输入：

> https://huggingface.co/Comfy-Org/sam3.1/blob/main/checkpoints/sam3.1_multiplex_fp16.safetensors放在/workspace/ComfyUI/models/checkpoints

在cloud-deploy/artifacts/model-info/目录生成sam3.1-multiplex-fp16.models.json

### 案例三：指定模型子目录

生成模型清单时，可以为 `models/<模型类别>/` 下的模型指定子目录，可以把模型放在子目录或多级子目录下`。指定了子目录但未点名文件时，应用于本次任务的全部模型。只点名部分文件时，仅这些文件使用子目录。

沿用案例一的模型资料，可以这样告诉 Codex。

向Codex输入：

~~~text
- [qwen_image_2.1_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_bf16.safetensors) (13.25 GB)
- [qwen_image_2.1_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/diffusion_models/qwen_image_2.1_int8_convrot.safetensors) (6.76 GB)

**text_encoders**

- [qwen3vl_8b_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_bf16.safetensors) (16.33 GB)
- [qwen3vl_8b_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_int8_convrot.safetensors) (8.71 GB) 
- [qwen3.5_9b_qwen_image_2.1_pe_i2i.int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3.5_9b_qwen_image_2.1_pe_i2i.int8_convrot.safetensors) (8.82 GB)

**vae**

- [qwen_image_2.1_vae_bf16.safetensors](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/vae/qwen_image_2.1_vae_bf16.safetensors) (644.2 MB)


## Model Storage Location


📂 ComfyUI/
├── 📂 models/
│   ├── 📂 diffusion_models/
│   │   ├── qwen_image_2.1_bf16.safetensors
│   │   └── qwen_image_2.1_int8_convrot.safetensors
│   ├── 📂 text_encoders/
│   │   ├── qwen3vl_8b_bf16.safetensors
│   │   ├── qwen3vl_8b_int8_convrot.safetensors
│   │   └── qwen3.5_9b_qwen_image_2.1_pe_i2i.int8_convrot.safetensors
│   └── 📂 vae/
│       └── qwen_image_2.1_vae_bf16.safetensors

子目录：qwen/v2
~~~


模型存放为一下位置为
```text
/workspace/ComfyUI/models/diffusion_models/qwen/v2/qwen_image_2.1_bf16.safetensors
/workspace/ComfyUI/models/text_encoders/qwen/v2/qwen3vl_8b_bf16.safetensors
/workspace/ComfyUI/models/vae/qwen/v2/qwen_image_2.1_vae_bf16.safetensors
```

下载、删除和 `--dry-run` 都会解析清单中的子目录引用。完整字段及限制见 [模型清单格式](model-management/references/manifest-format.md#用户指定子目录)。

## 在 Windows 生成云端发布版

1. 在 Windows 更新本次部署所需的模型清单和节点安装脚本。
2. 双击项目根目录的 [export-cloud-deploy.bat](export-cloud-deploy.bat)，生成或刷新 `cloud-deploy-release/`。发布版包含部署脚本和当前产物，已排除 Git 元数据。复制失败时会保留上一次的发布版。
3. 将 `cloud-deploy-release/` 上传到 Linux（云端）。主仓库会忽略这个本地发布目录。

云端需要 Bash、Python 3 和 Git。下载脚本会在缺少 aria2 时尝试安装。以下示例将发布版上传到了 `/workspace/cloud-deploy-release`，ComfyUI 根目录为 `/workspace/ComfyUI`。执行命令时使用实际路径。

```bash
cd /workspace/cloud-deploy-release
```

## 下载模型

### 下载一个模型

SAM 案例的清单只包含一个模型文件：

```bash
bash scripts/download.sh --comfy-root /workspace/ComfyUI \
  artifacts/model-info/sam3.1-multiplex-fp16.models.json
```

### 下载整个清单目录中的模型

传入目录时，会递归读取其中所有 `*.models.json`：

```bash
bash scripts/download.sh --comfy-root /workspace/ComfyUI artifacts/model-info/
```

## 删除模型

### 删除一个模型

```bash
bash scripts/delete.sh --comfy-root /workspace/ComfyUI \
  artifacts/model-info/sam3.1-multiplex-fp16.models.json
```

### 删除整个清单目录对应的模型

```bash
bash scripts/delete.sh --comfy-root /workspace/ComfyUI artifacts/model-info/
```

删除命令处理清单中列出的模型文件，保留清单文件和目录。

## 安装自定义节点

向Codex提供一个或多个插件的 GitHub 仓库链接，即可根据仓库安装说明生成 `cloud-deploy/artifacts/custom_nodes/` 下的安装脚本。多个仓库按提供顺序安装。

例如，可以这样提出需求：

> https://github.com/kijai/ComfyUI-KJNodes

在cloud-deploy/artifacts/custom_nodes目录下生成install-kjnodes.sh，在部署目录中执行：

```bash
bash artifacts/custom_nodes/install-kjnodes.sh /workspace/ComfyUI
```

如果 ComfyUI 使用虚拟环境，指定该环境的 Python 路径：

```bash
COMFYUI_PYTHON=/workspace/ComfyUI/.venv/bin/python \
  bash artifacts/custom_nodes/install-kjnodes.sh /workspace/ComfyUI
```

KJNodes 安装到 `/workspace/ComfyUI/custom_nodes/ComfyUI-KJNodes/`，依赖安装到所选的 Python 环境。

## 待改进

- 网络权限
- 插件脚本重构
- 配置文件
	- ComfyUI路径
	- 虚拟环境路径
- 测试了单个json模型文件下载、无需配套模型的自定义节点安装。一个目录的模型批量下载、单个模型删除、一个目录的模型批量删除、带配套模型的自定义节点安装未测试，及自动化测试
- 在其他环境配置codex hook未测试
- c站模型不能下载

## 项目权限设置

权限配置保存在项目根目录的 [.codex/config.toml](.codex/config.toml)。在 Codex模式才能使用。

### 选择权限方案

项目提供两套权限方案：

| 权限方案 | 用途 | 可写位置 |
| --- | --- | --- |
| `model-run`（默认） | 生成和更新模型清单、节点安装脚本 | `cloud-deploy/artifacts/` |
| `rules-maintenance` | 维护产物、项目规则、工具脚本和测试 | `cloud-deploy/artifacts/`、`cloud-deploy/scripts/`、`cloud-deploy/tests/`、`model-management/`、`AGENTS.md` |

两套方案都将产物仓库的 Git 元数据设为只读。

## Codex 自动提交

启用 Stop hook 后，每次 Codex 修改文件并正常结束一轮任务，主仓库和产物仓库都会各自检查当前分支和改动。任一仓库只要当前分支名以 `agent-` 开头且有文件改动，就会在该仓库自动生成本地提交。两个仓库都满足条件时，各提交一次。

### 在 Windows 上启用

1. 在 PowerShell 运行 `git --version` 和 `py -3 --version`，确认 Git 和 Python 启动器可用。
2. 在 Codex 中信任项目。需要手动设置信任时，打开用户目录下的 `.codex/config.toml`，将下面的路径替换为项目的实际位置。如果设置了 `CODEX_HOME`，使用该目录中的 `config.toml`。已有同一路径的项目配置时，只更新其 `trust_level`。

   ```toml
   [projects.'D:\Projects\ComfyDeploy']
   trust_level = "trusted"
   ```

   如果以前关闭过 Hooks，在用户配置的 `[features]` 表中将 `hooks` 设为 `true`。
3. 重新打开 Codex 项目，在 **Settings > Hooks** 中审阅并启用本项目的 Stop hook。使用 Codex CLI 时，可通过 `/hooks` 设置。

### 为任务选择分支

在项目根目录，按需要为对应仓库创建 `agent-` 分支。

```powershell
# 主仓库
git switch -c agent-project

# 产物仓库
git -C cloud-deploy/artifacts switch -c agent-models
```

完成任务后，可以分别查看两个仓库的最新提交和工作区状态。

```powershell
git log -1 --oneline
git status --short
git -C cloud-deploy/artifacts log -1 --oneline
git -C cloud-deploy/artifacts status --short
```

自动提交会包含该仓库当前的改动，包括手动修改。遇到未完成的合并、变基或冲突时，会跳过该仓库的提交。需要和其他人同步时，可以再将本地提交推送到各自的远程仓库。

可在 **Settings > Hooks** 或 CLI 的 `/hooks` 中停用自动提交。 [Codex Hooks 文档](https://learn.chatgpt.com/docs/hooks)

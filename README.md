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

model-management/   项目操作指南和参考文档
AGENTS.md           AI 助手的项目工作约定
```
## 克隆并创建Codex项目

### 1. 克隆仓库

在准备存放项目的目录打开 PowerShell，从本仓库页面复制克隆地址，替换命令中的 `仓库克隆地址`：

```powershell
git clone https://github.com/RebortQu/ComfyDeploy
```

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

## 云端环境

克隆主仓库后，在 `cloud-deploy/artifacts/` 检出独立的产物仓库。将包含产物的 `cloud-deploy/` 上传到 Linux（云端），上传时排除 `artifacts/.git/`。以下假设部署目录为 `/workspace/cloud-deploy`，已有的 ComfyUI 根目录为 `/workspace/ComfyUI`，按实际位置替换。

云端运行环境需要：

- Python 3
- 可自动检查有没有aria2，如没有则自动安装
- Git

以下命令均在部署目录内执行：

```bash
cd /workspace/cloud-deploy
```

## 下载模型

### 下载一个模型

SAM 案例的清单只包含一个模型文件：

```bash
bash scripts/download.sh --comfy-root /workspace/ComfyUI \
  artifacts/model-info/sam3.1-multiplex-fp16.models.json
```

则下载该清单中的三个 BF16 模型文件。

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
- 产物提交和代码提交分离

## 项目权限设置

权限配置保存在项目根目录的 [.codex/config.toml](.codex/config.toml)。在 Codex模式才能使用。

### 选择权限方案

项目提供两套权限方案：

| 权限方案 | 用途 | 可写位置 |
| --- | --- | --- |
| `model-run`（默认） | 日常生成、更新模型清单 | `cloud-deploy/artifacts/model-info/` |
| `rules-maintenance` | 维护项目规则、工具脚本和测试 | `cloud-deploy/scripts/`、`cloud-deploy/tests/`、`model-management/`、`AGENTS.md` |

## Stop hook的设置和使用方法

本项目的 Stop hook 会在 Codex 一轮回复正常结束时分别检查主仓库和产物仓库。每个仓库在 `agent-` 开头的分支上有改动时会自动创建本地提交。若 `cloud-deploy/artifacts/.git/` 不存在，跳过产物仓库。

仓库已包含以下文件，克隆项目时保留即可：

- [.codex/hooks.json](.codex/hooks.json)：注册 Stop 事件及执行命令。
- [.codex/hooks/stop_commit.py](.codex/hooks/stop_commit.py)：分别检查两个仓库的分支和工作区。

### 设置方法（Windows）

1. 确认已安装 Git、Python 3 和 Python Launcher。在 PowerShell 中检查：

   ```powershell
   git --version
   py -3 --version
   ```

   Windows 下的 hook 使用 `py -3` 启动 Python；其他平台使用 `python3`。
```

3. 设置信任此项目。在 PowerShell 中打开用户级 Codex 配置：

   ```powershell
   notepad "$env:USERPROFILE\.codex\config.toml"
```

   在文件末尾添加以下内容，将路径替换为实际克隆位置：

   ```toml
   [projects.'D:\StableDiffusion\cloud\ComfyDeploy']
   trust_level = "trusted"
   ```

   若已有同一路径的项目配置节，只修改该节的 `trust_level`，保留其他设置。这里编辑的是用户目录下的配置文件；信任设置须写入该文件。若设置了 `CODEX_HOME`，则编辑该目录中的 `config.toml`。配置项见[官方配置参考](https://learn.chatgpt.com/docs/config-file/config-reference)。

4. Hooks 默认开启。如果此前关闭过，在用户级配置的 `[features]` 表中设为：

   ```toml
   [features]
   hooks = true
   ```

   已有 `[features]` 表时，在现有表中修改或添加 `hooks`，保留表内其他设置。

5. 保存配置并重新打开 Codex，进入本项目。点击输入框附近的 **Review hooks（审阅 Hooks）**，或打开 **Settings > Hooks（设置 > Hooks）**，找到来源为本项目 `.codex/hooks.json` 的 Stop hook，审阅命令后将其设为信任并启用。使用 Codex CLI 时，可输入 `/hooks` 完成同样的操作。Hook 定义更新后需要重新审核。

### 使用方法

在项目根目录创建用于任务的分支，名称以 `agent-` 开头，例如：

```powershell
git switch -c agent-models
```

随后在 Codex 中使用该分支完成模型清单、节点脚本或其他项目修改。每轮回复正常结束时，hook 会检查并提交改动。

完成后可在项目根目录查看结果：

```powershell
git log -1 --oneline
git status --short
git -C cloud-deploy/artifacts log -1 --oneline
git -C cloud-deploy/artifacts status --short
```

成功提交的信息固定为 `chore: save Codex task changes`。没有改动时不会创建空提交；分支名不以 `agent-` 开头时直接跳过。

### 提交范围与停用

- 脚本使用 `git add --all -- .` 暂存当前仓库的改动，包含已跟踪文件的修改与删除、未被忽略的新文件，以及已有暂存改动。你手工修改的项目文件也会一并提交。
- 存在未完成的合并、变基、cherry-pick、revert 或未解决冲突时，脚本会跳过该仓库。提交还需要 hook 执行环境具备 Git 索引和对象库的写入权限。
- 生成的提交保存在本地，需要同步远程时再自行推送。

需要停用时，在 **Settings > Hooks** 中禁用本项目的 Stop hook；CLI 中通过 `/hooks` 禁用。Hook 的加载与审核规则见[官方 Hooks 文档](https://learn.chatgpt.com/docs/hooks)。

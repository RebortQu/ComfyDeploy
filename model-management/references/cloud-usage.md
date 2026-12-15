# Linux（云端） 用法

将项目里的 `cloud-deploy/` 上传到 Linux（云端），包括 `scripts/`、`tests/` 和产物仓库里的清单及安装脚本。上传时排除 `artifacts/.git/`。下载和首次验收使用 Bash、Python 3 和 `aria2c`，删除使用 Bash 和 Python 3。Bash 脚本使用 LF 换行。

用户指定的模型子目录保存在清单顶层的 `subdirectories` 对象中，相应 `directory` 用 `models/<类别>/${键名}` 引用，格式见 [用户指定子目录](manifest-format.md#用户指定子目录)。例如 `"subdirectories": {"qwen": "qwen/v2"}` 配合 `"directory": "models/diffusion_models/${qwen}"`，最终下载到 `<ComfyUI 根目录>/models/diffusion_models/qwen/v2/<模型文件名>`。跨类别的同一子目录复用同一键。脚本会在预检前解析引用，下载、删除、报告和目标去重均使用解析后的路径，无需新增命令行参数。未指定子目录的原有清单保持原目录；脚本不按模型名称自动分类。

以下假设部署目录上传到了 `/workspace/cloud-deploy`。首次部署时进入该目录并运行验收。验收使用临时目录运行行为测试，再用 `aria2c` 下载并校验一个[固定版本的公开小文件](cnb.md#linux-联网验收样本)。

```bash
cd /workspace/cloud-deploy
bash tests/run-linux-validation.sh
```

验收通过后，在 `cloud-deploy/` 内对实际目标执行 `--dry-run`。将 `/workspace/ComfyUI` 换成目标机器上已存在的 ComfyUI 根目录，末尾填此次要处理的清单文件或目录。以下示例选用 Qwen 基础版的清单。

```bash
# 预览并用小范围请求核实下载入口
bash scripts/download.sh --dry-run --comfy-root /workspace/ComfyUI \
  artifacts/model-info/qwen-image-2.1-bf16.models.json
```

下载预览通过后，再运行实际下载。

```bash
bash scripts/download.sh --comfy-root /workspace/ComfyUI \
  artifacts/model-info/qwen-image-2.1-bf16.models.json
```

需要删除时，先用对应清单预览目标。

```bash
bash scripts/delete.sh --dry-run --comfy-root /workspace/ComfyUI \
  artifacts/model-info/qwen-image-2.1-bf16.models.json
```

预览通过后，使用同一条删除命令并去掉 `--dry-run`。可在一个命令中传多个清单文件或目录。传入 `artifacts/model-info/` 会递归处理其中全部 `*.models.json`，不跟随目录符号链接。相同目标且内容一致时会去重；冲突会让整批预检失败。

实际下载通过只读预检后才检查 `aria2c`，缺少时通过系统包管理器安装。支持 apt-get、dnf、yum、apk、zypper 和 pacman，使用 root 权限或免交互的 `sudo`。安装失败时整批停止。`--dry-run`、`verify-sources` 和删除操作均无需安装 `aria2c`。

使用 APT 安装缺少的 `aria2c` 时，脚本先运行 `apt-get update`。即使更新因第三方软件源报错，脚本也会接着运行 `apt-get install -y aria2`。APT 依据系统现有的软件源和签名验证设置决定可用的索引。脚本保留 APT 的原始诊断，安装失败时报告更新和安装命令的退出状态，并停止整批下载。

新下载和续传均由 `aria2c` 执行，每个文件最多使用 4 个连接。可续传的数据和 `.aria2` 控制文件保存在目标旁的 `<文件名>.aria2-work/`。使用同一份清单重新运行下载命令，脚本核对暂存内容、控制文件和范围响应后续传。旧版 `.part` 通过状态和远端前缀校验后会复制到暂存目录，由 `aria2c` 续传。复制时需要容纳旧前缀的额外空间。传输完成后，脚本按清单校验整个文件的大小和 SHA-256，通过后才原子建立正式模型文件。已有正式文件校验失败时会停止并保留该文件。

传输时，脚本通过标准错误实时显示 `aria2c` 的进度、连接数、下载速度和可用的预计剩余时间。交互式终端在同一行刷新，重定向时每次更新单独占一行。传输结束后还需完成文件大小和 SHA-256 校验，最终结果以标准输出中的 JSON 报告为准。

只读预检验证整个 HTTPS 跳转链。正式传输使用 `aria2c` 的重定向行为和 HTTPS 证书校验。

删除只处理“ComfyUI 根目录 + 解析子目录引用后的 directory + filename”精确目标，保留清单、目录和下载中的临时文件。任一目标缺失会在删除任何文件前终止。删除前使用与下载时相同子目录配置的清单并核对 `--dry-run` 中的路径。预览中的同一路径可能仍被其他工作流使用。

程序输出 JSON 报告。`status=failed` 或进程非零表示失败；查看 `phase`、`failure`、`completed` 和 `not_executed`。运行中失败不会撤销此前已完成的项目。

Windows 仅用于清单检查和 `--dry-run`；真实修改要求 Linux 的目录锁和安全文件描述符语义。Git Bash／MSYS 不能代替 Linux 验收。

## Bash 换行报错

若出现 `set: p: invalid option name`、`pipefail` 相关错误或 `$'\r': command not found`，先检查脚本是否被转换成了 Windows CRLF 换行。仓库的 `.gitattributes` 用 `*.sh text eol=lf` 固定 Bash 脚本为 LF；直接上传 Windows 文件时，也必须保留 LF。

已上传的副本可在云端 `cloud-deploy/` 目录修复，只转换 Bash 文件行尾，不修改清单或模型：

```bash
find scripts tests artifacts/custom_nodes -type f -name '*.sh' -exec sed -i 's/\r$//' {} +
```

随后按上文执行首次 Linux 验收与下载 `--dry-run`，通过后再运行实际下载命令。

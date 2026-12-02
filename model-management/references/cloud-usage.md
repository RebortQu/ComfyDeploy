# Linux／Cloud Studio 用法

将项目里的 `cloud-deploy/` 整个上传到 Linux／Cloud Studio。它包含 `scripts/`、`model-info/` 和 `tests/`。下载和首次验收依赖 Bash、Python 3 和 GNU Wget，删除依赖 Bash 和 Python 3。Bash 脚本使用 LF 换行。

以下假设部署目录上传到了 `/workspace/cloud-deploy`。首次部署时进入该目录并运行验收。验收使用临时目录运行行为测试，再用 GNU Wget 下载并校验一个[固定版本的公开小文件](cnb.md#linux-联网验收样本)。

```bash
cd /workspace/cloud-deploy
bash tests/run-linux-validation.sh
```

验收通过后，在 `cloud-deploy/` 内对实际目标执行 `--dry-run`。将 `/workspace/ComfyUI` 换成目标机器上已存在的 ComfyUI 根目录，末尾填此次要处理的清单文件或目录。以下示例选用 Qwen 基础版的清单。

```bash
# 预览并用小范围请求核实下载入口
bash scripts/download.sh --dry-run --comfy-root /workspace/ComfyUI \
  model-info/qwen-image-2.1-bf16.models.json
```

下载预览通过后，再运行实际下载。

```bash
bash scripts/download.sh --comfy-root /workspace/ComfyUI \
  model-info/qwen-image-2.1-bf16.models.json
```

需要删除时，先用对应清单预览目标。

```bash
bash scripts/delete.sh --dry-run --comfy-root /workspace/ComfyUI \
  model-info/qwen-image-2.1-bf16.models.json
```

预览通过后，使用同一条删除命令并去掉 `--dry-run`。可在一个命令中传多个清单文件或目录。传入 `model-info/` 会递归处理其中全部 `*.models.json`，不跟随目录符号链接。相同目标且内容一致时会去重；冲突会让整批预检失败。

下载使用 `.part` 和 `.part.state.json`，默认串行、单次 wget 请求，不自动重试。续传要求状态中的 URL、SHA-256、大小和本地部分文件摘要都匹配，并用范围请求证明远端仍是同一对象。完成后计算完整 SHA-256，再原子建立正式文件；已有未通过验证的正式文件不会覆盖。

删除只处理“ComfyUI 根目录 + directory + filename”精确目标，保留清单和目录。任一目标缺失会在删除任何文件前终止。第一版不清理 `.part`，也不建立共享模型所有权数据库；预览中的同一路径可能仍被其他工作流使用。

程序输出 JSON 报告。`status=failed` 或进程非零表示失败；查看 `phase`、`failure`、`completed` 和 `not_executed`。运行中失败不会撤销此前已完成的项目。

Windows 仅用于清单检查和 `--dry-run`；真实修改要求 Linux 的目录锁和安全文件描述符语义。Git Bash／MSYS 不能代替 Linux 验收。

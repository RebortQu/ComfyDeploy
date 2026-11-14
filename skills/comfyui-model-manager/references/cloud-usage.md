# Linux／Cloud Studio 用法

依赖：Bash、Python 3、GNU Wget。将整个 `scripts/` 目录和所需 `*.models.json` 复制到云端。`--comfy-root` 必须指向已经存在的 ComfyUI 根目录。

```bash
# 预览多个清单文件或清单目录；下载预览会用小范围请求核实入口
bash scripts/download.sh --dry-run --comfy-root /workspace/ComfyUI \
  model-info/image extra.models.json

# 串行下载；全量预检通过后才开始
bash scripts/download.sh --comfy-root /workspace/ComfyUI \
  model-info/image extra.models.json

# 预览和执行精确删除
bash scripts/delete.sh --dry-run --comfy-root /workspace/ComfyUI model-info/old
bash scripts/delete.sh --comfy-root /workspace/ComfyUI model-info/old
```

目录参数会递归查找 `*.models.json`，不跟随目录符号链接。清单中相同目标且内容一致会去重；冲突会让整批预检失败。

下载使用 `.part` 和 `.part.state.json`，默认串行、单次 wget 请求，不自动重试。续传要求状态中的 URL、SHA-256、大小和本地部分文件摘要都匹配，并用范围请求证明远端仍是同一对象。完成后计算完整 SHA-256，再原子建立正式文件；已有未通过验证的正式文件不会覆盖。

删除只处理“ComfyUI 根目录 + directory + filename”精确目标，保留清单和目录。任一目标缺失会在删除任何文件前终止。第一版不清理 `.part`，也不建立共享模型所有权数据库；预览中的同一路径可能仍被其他工作流使用。

程序输出 JSON 报告。`status=failed` 或进程非零表示失败；查看 `phase`、`failure`、`completed` 和 `not_executed`。运行中失败不会撤销此前已完成的项目。

Windows 仅用于清单检查和 `--dry-run`；真实修改要求 Linux 的目录锁和安全文件描述符语义。Git Bash／MSYS 不能代替 Linux 验收。

首次部署到目标 Linux／Cloud Studio 后，在项目根目录运行 `bash tests/run-linux-validation.sh`。它会用临时目录运行行为测试，并通过 GNU wget 下载固定提交的 4,102 字节 CNB README 来验证实际下载通道；不会下载模型或修改 ComfyUI。全部通过后再对正式清单执行 `--dry-run`。

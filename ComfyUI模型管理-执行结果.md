# ComfyUI 模型管理执行结果

当前操作见 [项目操作指南](model-management/README.md) 和 [CNB 来源规程](model-management/references/cnb.md)。

## 2026-11-25 云端部署目录

- 批处理脚本、正式清单和首次部署验收文件位于 `cloud-deploy/`，上传和运行步骤见 [云端用法](model-management/references/cloud-usage.md)。
- 迁移后通过 14 项 Windows 行为测试、3 个 Bash 文件的语法与 LF 检查。下载和删除两个入口都能在 Git Bash 中从部署目录启动并显示帮助。
- Qwen 子任务打开了三个 CNB 文件页。Windows 实时范围请求遇到 `WinError 10013`，因此当时的 Qwen BF16 清单保留了 2026-10-20 的三个 HTTP 206 探测。生产解析器通过全部三项。
- SAM 的历史测试清单通过生产解析器检查。本次无法读取 [CNB 文件页](https://cnb.cool/ai-models/Comfy-Org/sam3.1/-/blob/main/checkpoints/sam3.1_multiplex_fp16.safetensors)及提交，终端范围请求也返回 `WinError 10013`。正式清单待核实 CNB 文件后发布。
- 目标 Cloud Studio 暂无可用会话，Linux 首次部署验收、现场预检和实际模型下载均未执行。

## 2026-11-25 直接从 CNB 核验

Hugging Face 文件地址只用于生成 CNB 候选 URL。四个公开文件页均打开成功。生产解析器通过了当时 Qwen BF16 清单的三项和 SAM FP16 清单的一项。14 项 Windows 测试和三个 Bash 脚本的语法检查均通过。

当时的 Windows 终端无法建立范围请求的 HTTPS 连接。正式清单保留了各稳定下载链接的既有 HTTP 206 记录。Qwen 的入口探测日期为 2026-10-20，SAM 为 2026-11-23。Linux／Cloud Studio 实时预检、完整模型下载及完整文件摘要复算待实际运行。

## 2026-11-25 项目内迁移与复验

- 项目操作文档和参考资料归入 `model-management/`。下载、删除以及共用 Python 脚本当时放在项目根目录的 `scripts/`。
- Windows 上的 12 项 Python 行为测试和三个 Bash 脚本的语法检查通过。现有 Qwen 和 SAM 测试清单分别通过 3 项和 1 项解析。解析器支持带时区的七位小数秒。
- 两份需求按 Qwen、SAM 的顺序处理。四个文件的 CNB 公开页都能打开。
- 此阶段的新范围请求在 Windows 终端遇到 `WinError 10013`，当时停止了正式清单的发布。

## 2026-10-20 历史记录

| 项目 | 结果 |
| --- | --- |
| Qwen CNB 来源 | 打开三个公开文件页，三个 LFS 入口均通过 4 KiB HTTP 206 探测 |
| 正式清单 | 当时在 `model-info/qwen-image-2.1-bf16.models.json` 生成了包含三个 BF16 组件的清单 |
| 批处理行为 | 递归扫描、去重、冲突、路径拒绝、全量预检、下载、验证跳过、安全续传、运行中失败停止、精确删除均有自动测试 |
| 在线预检 | 正式 Qwen 清单通过生产代码 `download --dry-run`；只读取每个入口前 4 KiB |
| 原始输入 | 保存了 `作者说明.txt` 和当时使用的 Qwen 模板文本摘要 |

自动测试共 9 项，全部通过。Python 编译检查、两个 Bash 入口语法检查通过；`.sh` 使用 LF 换行。

### 当时的云端验收状态

当时的检查使用 Windows 和 Git Bash。真实 Linux 的执行结果需在目标环境取得。

实际 Linux／Cloud Studio 中仍需使用临时小文件与本地模拟响应验证 GNU wget 下载、续传、目录锁和 Linux `dir_fd` 文件操作。正式 Qwen 大模型没有下载，ComfyUI 推理也没有执行。

部署验收命令见 [云端用法](model-management/references/cloud-usage.md)。测试在临时目录运行。

## 文件入口

- [项目操作指南](model-management/README.md)
- [Qwen 历史来源报告](evidence/qwen-image-2.1-source-verification.md)
- [批处理行为测试](cloud-deploy/tests/test_model_batch.py)

## 原输入完整性

| 文件 | SHA-256 |
| --- | --- |
| 作者说明.txt | `59AC1DC61AB05A79735EB397919D5FFBBC6845686D7D21062F9624F3D4B7DB12` |
| qwen2.1.txt | `1C34C28966E9EB8048BDE690F48EFD09D2DECF920FDD90AFFF484C646046399B` |

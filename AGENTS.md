# ComfyUI 模型管理项目

在处理模型来源、清单、下载或删除任务前，阅读 [项目操作指南](model-management/README.md) 和相应参考文档。以项目脚本和正式 `*.models.json` 为执行依据；执行计划和执行结果用于了解设计与历史。

## 原则

- 用户在模型请求中提到上传、下载、复制、添加、放到指定目录等操作时，任务范围一律限于在 Windows 本地生成或更新并校验 `*.models.json` 清单。用户提供的路径仅用于确定清单中的目标位置。
- 模型子目录完全按用户要求设置，AI 不得自行新增、改名或按模型名称推断分类目录。用户未指定子目录时保留原 `directory`，不添加 `subdirectories`；指定子目录但未说明对应模型文件时，应用于此次任务的全部模型文件，明确指定文件时仅应用于这些文件。子目录可为 `qwen/v2` 等多级相对路径，放在 `models/<ComfyUI 模型类别>/` 之后。清单顶层用可选 `subdirectories` 对象集中记录，每个不同子目录仅一个键值对，跨类别复用同一键；相应 `directory` 写作 `models/<类别>/${键名}`，由项目脚本解析。只更新本次任务涉及的清单，不批量改写已有清单。具体格式见 [清单格式](model-management/references/manifest-format.md#用户指定子目录)。
- 替换模型链接时，只对照模型名称、相关文本内容和链接。不比较两站的 `sha256`、Git LFS OID、文件字节数或其他文件属性。仅获取或替换链接时，取得 CNB 下载链接即可，无需任何其他检查。
- 替换链接或整理下载清单时，无需查看 Git LFS 指针，也无需把指针里的摘要和字节数与 CNB 文件页、下载链接或入口响应做比较。

## 工作范围

- 用户提供一个或多个 ComfyUI 扩展插件的 GitHub 仓库链接时，按给定顺序阅读各仓库 README，依照[插件安装规程](model-management/references/custom-nodes.md)生成一个 `cloud-deploy/artifacts/custom_nodes/*.sh`。优先按 README 的安装或依赖说明编写，缺少说明时才使用仓库顶层的 `requirements.txt`。README 要求安装的模型按下文生成正式清单，并由插件脚本调用 `scripts/download.sh`。
- Windows 本地负责识别模型组件、选择精度、核实来源、生成和检查清单。Linux／Cloud Studio 负责按清单实际下载或删除模型。
- 生成清单、演示命令或执行 `--dry-run` 不代表已下载模型。只有用户要求下载或删除时，才执行相应实际操作。
- 处理官方模板、仓库或文件链接时，识别同一工作流所需的全部组件。未指定精度时，在同版本、同用途且兼容的候选中选择适用的较高精度；用户明确指定的文件与位置应保留。

## 来源与清单

- 按模型名称、相关文本内容和链接，为每个必要组件定位对应的 CNB 文件。
- 按 [CNB 来源规程](model-management/references/cnb.md)从 Hugging Face 链接定位 CNB 文件页并获取下载链接。生成下载清单时，SHA-256 取自 CNB 稳定下载链接，精确字节数取自入口范围响应，供下载校验使用。
- 发布下载清单前检查 CNB 稳定入口的范围响应。当前终端在建立连接时被拒绝，可按该规程使用同一稳定下载链接的已有 HTTP 206 记录，并标明原探测时间。实际下载仍须在目标环境实时预检。
- 全部必要组件核实成功后，才生成或覆盖正式 `*.models.json`。任一组件缺失、CNB 下载参数缺失或下载入口无效时，停止本次任务，说明原因，保留原正式清单。不要生成部分清单、空链接或占位条目。
- 按 [清单格式](model-management/references/manifest-format.md)填写字段，并将正式清单保存到 `cloud-deploy/artifacts/model-info/`。最终模型路径由 `--comfy-root`、解析子目录引用后的 `directory` 与 `filename` 决定；下载、删除、预检和目标去重共用这一解析结果。

## 批量下载与删除

- 部署时上传整个 `cloud-deploy/`。在云端的 `cloud-deploy/` 目录运行 `scripts/download.sh` 和 `scripts/delete.sh`。先确认 `--comfy-root` 指向已存在的 ComfyUI 根目录，对所有输入清单及目标做只读预检。任一项失败，整批停止。具体命令见 [云端用法](model-management/references/cloud-usage.md)。
- 下载前先运行 `--dry-run`。实际下载通过只读预检后，检查 `aria2c`，缺少时安装，再开始传输。`--dry-run`、来源核验和删除都不安装 `aria2c`。新下载和续传均由 `aria2c` 执行。完成时以清单校验完整文件的大小和 SHA-256，通过后才原子建立正式模型文件，保留已有但未通过验证的正式文件。
- 删除前同样先运行 `--dry-run`；仅删除清单精确列出的模型目标，不把传入的清单目录本身解释为删除目标。
- 云端首次部署时在 `cloud-deploy/` 内先运行 `bash tests/run-linux-validation.sh`。Windows 本地测试、在线小范围探测与 Linux 实际下载是不同的验证阶段，汇报时分别说明。

## 工具与汇报

- 下载脚本由 Python 调用 `aria2c`。实际执行时使用这套脚本和已经核实的正式清单。
- 回复用户时列出每个组件的文件名、精度、CNB 文件页或下载入口、目标位置及核实依据；明确说明已完成的验证阶段和未执行的实际操作。凭据只用本地正常配置，不写入链接、清单或日志。

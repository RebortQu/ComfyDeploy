# ComfyUI 模型管理

Windows 本地负责整理资料和生成清单。Linux（云端） 按清单下载或删除模型。批处理接受单个清单文件，也可以递归扫描清单目录。

部署时上传项目中的 [cloud-deploy/](../cloud-deploy/)。`scripts/` 和 `tests/` 存放批处理脚本和云端验收测试。正式清单在 `artifacts/model-info/`，为插件生成的 Bash 安装脚本在 `artifacts/custom_nodes/`。部署时排除独立产物仓库的 `artifacts/.git/`。

## 选择操作

- 收到 ComfyUI 扩展插件的 GitHub 仓库链接时，按[插件安装规程](references/custom-nodes.md)阅读 README，生成这一批插件的安装脚本及所需模型清单。
- 整理模板、仓库页或具体文件链接时，先读 [精度与来源](references/precision-and-sources.md)。
- 生成或检查 `*.models.json` 时，读 [清单格式](references/manifest-format.md)。
- 下载、删除或部署到云端时，按 [云端用法](references/cloud-usage.md) 调用项目的 Bash 入口。
- 仅获取或替换模型链接时，按 [获取 CNB 下载链接](references/cnb.md#2-获取-cnb-下载链接) 操作。

## 统一失败规则

1. 按本次任务核实其所需的组件、目标和输入。任何文件、字段、来源、入口或清单所需的下载参数缺失，格式错误，目标冲突，路径越界或校验失败，都停止整批并报告阶段、对象、原因和修复条件。
2. 全部组件通过后，一次性写入完整的正式 `*.models.json`。失败时保留已有正式清单。
3. 下载与删除先完成全部只读预检，才开始修改。执行中失败立即停止后续任务，报告已完成、失败和待执行的项目，并保留部分文件供诊断。

## 整理与核实流程

1. 解析 Markdown／TXT 中的 Model Links、组件分组、目录树、文件页和具体下载链接。Guide、Report Issue 等只用于理解背景，不作为下载项。
2. 先按同一模型系列、版本、用途、组件和加载方式确定完整集合。基础版不混入 Turbo、Prompt Enhancer、ControlNet、LoRA 或其他规模模型。分片模型包含全部必需分片及索引／配置。
3. 用户明确指定文件或精度时遵守该选择。只有官方模板时，其中的精度后缀只是候选；用户未另行指定就选择同仓库中适用的最高精度版本。每个组件独立选择。
4. 保留用户、模板或加载节点指定的真实存放目录。`directory` 相对于运行时 `--comfy-root`；只在含义明确时归一化 `./models/...` 或 `ComfyUI/models/...`。不把所有 UNet／CLIP 强制改到固定目录。用户指定子目录时，按 [清单格式](references/manifest-format.md#用户指定子目录)将其集中写入顶层 `subdirectories`，在 `models/<ComfyUI 模型类别>/` 后用 `${键名}` 引用，支持 `qwen/v2` 等多级目录；同一子目录跨类别只存一份。未说明对应文件时应用于此次任务全部模型文件，明确指定部分文件时仅应用于这些文件。未指定子目录则保留原目录并省略 `subdirectories`，AI 不得按模型名自动分类、擅自新增或修改子目录，也不批量改写本次任务以外的清单。
5. 按模型名称、相关文本内容和链接定位每个组件的 [CNB 文件页](references/cnb.md)，再复制下载链接。仅获取或替换链接时，到此即可。
6. 需要生成下载清单时，按 [清单格式](references/manifest-format.md) 和 [入口核验步骤](references/cnb.md#3-核验下载入口) 整理全部组件，在 `cloud-deploy/artifacts/model-info/` 保存 UTF-8 正式清单，并报告每个组件的文件名、精度、镜像入口、目标位置及核实依据。同名测试需求可用文件名作为清单名主干。

按用户要求执行实际下载或删除。报告时分别说明本地清单检查、在线入口探测、真实云端操作的结果。

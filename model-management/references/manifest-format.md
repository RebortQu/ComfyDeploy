# 模型清单格式 v1

正式清单保存在 `cloud-deploy/artifacts/model-info/`，使用 UTF-8 JSON，文件名以 `*.models.json` 结尾。脚本只读取数据，不能通过 `source` 或 `eval` 执行清单。

## 必需字段

| 字段 | 类型与约束 |
| --- | --- |
| `schema_version` | 整数 `1` |
| `name` | 非空模型集合名称 |
| `files` | 非空数组，覆盖本次完整必要文件集合 |
| `component` | 组件角色，如 `diffusion_model`、`text_encoder`、`vae`、`checkpoint`、`lora` |
| `filename` | 单个安全文件名，不含路径、查询参数或内部 `.part` 后缀 |
| `directory` | 相对 `--comfy-root` 的 POSIX 目录，可按下文引用用户子目录；解析后不允许绝对路径、空段、`.`、`..` 或反斜杠 |
| `precision` | 完整精度／量化标签，如 `bf16`、`int8_convrot`；索引等不适用时用 `not-applicable` |
| `url` | 按 [CNB 来源规程](cnb.md#3-核验下载入口)核实的稳定入口 |
| `size_bytes` | CNB 入口范围响应 `Content-Range` 中的正整数字节数 |
| `sha256` | CNB 稳定下载链接中 `/-/lfs/` 和 `?name=` 之间的 64 个小写十六进制字符 |
| `source_verification` | 输入地址、CNB 文件页、核实时间及结构化证据 |

第一版将 `size_bytes` 与 `sha256` 设为执行必需字段，以保证已有文件验证、目标去重、续传身份和最终完整性；未知时不能发布正式清单。

## 用户指定子目录

顶层可选字段 `subdirectories` 是专门存放本清单中用户子目录的非空对象。每个不同子目录只记录一个键值对，同一子目录在不同模型类别下复用同一键；有几个不同子目录就记录几个键值对。值只填写子目录，例如 `qwen` 或 `qwen/v2`，不包含 `models/`、模型类别或文件名。所有键必须被本清单的 `directory` 引用。

以下仅为结构片段，省略了模型条目的其他必需字段，不能直接作为正式清单：

```json
{
  "subdirectories": {
    "qwen": "qwen/v2"
  },
  "files": [
    {"directory": "models/diffusion_models/${qwen}"},
    {"directory": "models/vae/${qwen}"}
  ]
}
```

运行时分别解析为 `models/diffusion_models/qwen/v2` 和 `models/vae/qwen/v2`。如果将 `qwen` 的值设为 `qwen`，则分别得到 `models/diffusion_models/qwen` 和 `models/vae/qwen`，仍只需要一个键值对。最终路径为 `--comfy-root + / + 解析后的 directory + / + filename`。

- 只有用户明确指定时才设置子目录。用户没有说明对应哪些模型文件时，默认应用于此次任务全部模型文件；明确指定部分文件时，仅这些条目使用引用。其他条目保留原 `directory`。
- 用户未指定子目录时，省略 `subdirectories`，保留原目标目录。AI 不得根据模型名称自动创建分类目录，不得自行新增、改名或修改用户子目录，也不批量改写本次任务以外的清单。
- 键名使用字母、数字、下划线或连字符，支持中文等 Unicode 字符（Python 正则 `\w` 或 `-`）。值必须是安全的相对 POSIX 子目录，支持多级；禁止绝对路径、反斜杠、冒号、空段、`.`、`..`、控制字符和嵌套 `${...}` 引用。可以有末尾 `/`，解析时去除；去除后相同的值必须合并为一个键值对。
- 引用只能作为 `models/<类别>/${键名}` 的最后一段，允许末尾 `/`，不能在引用之后追加路径。仅 `directory` 支持这一引用，其他字段不作子目录替换。未知键、格式错误、空映射、未使用的键或重复子目录值均会使整批解析失败。
- `${键名}` 是项目脚本约定的文本格式，由 `cloud-deploy/scripts/model_batch.py` 解析；JSON 本身不会替换变量，也不读取环境变量或执行表达式。下载、删除、`--dry-run`、本地结构检查及目标去重都使用解析后的路径。

`schema_version` 仍为 `1`。没有子目录字段和引用的原有清单继续按原路径处理。

## 来源核实与检查

`source_verification` 必须包含：

- `original_url`：用户输入地址，无凭据；
- `cnb_file_url`：核实过的公开 CNB 文件页，仓库与文件名对应 `url` 和 `filename`；
- `verified_at`：本次来源核验完成时间，使用带时区的 ISO 8601 格式，支持 PowerShell／.NET 输出的七位小数秒；
- `evidence`：填写 `method: cnb-lfs-sha256` 和 `entry_probe`。探测记录包含 `url`、`checked_at`、`status`（206）、`content_range`、`content_type` 和 `bytes_read`。字段取值和已有记录的使用条件见 [CNB 来源规程](cnb.md)。

按 Hugging Face 链接映射生成清单时，CNB 文件页保留原仓库、ref 和路径，并加上 CNB 的 `ai-models/` 前缀。

同一目标在多份清单中重复出现，只有组件、精度、大小和 SHA-256 全部一致时才能去重。目标以解析子目录引用后的完整相对路径为准，目标相同而内容不同须在写入前终止。

先在临时结果中验证完整组件集合和全部字段，再原子替换单个正式清单；多个清单先全部验证再发布。示意占位符不能保存在会被扫描的 `*.models.json` 中。

在项目根目录用生产解析器做本地结构检查。命令固定，最后的参数换成待检查的清单文件或目录。

```powershell
python -B -c "import sys; sys.path.insert(0, 'cloud-deploy/scripts'); from model_batch import load_tasks; print('Valid entries:', len(load_tasks(sys.argv[1:])))" 'cloud-deploy/artifacts/model-info/实际清单.models.json'
```

这条命令只读取和解析清单。入口响应和云端目标另按 [云端用法](cloud-usage.md)预检。

# 模型清单格式 v1

正式清单使用 UTF-8 JSON，文件名以 `*.models.json` 结尾。脚本只读取数据，不能通过 `source` 或 `eval` 执行清单。

## 必需字段

| 字段 | 类型与约束 |
| --- | --- |
| `schema_version` | 整数 `1` |
| `name` | 非空模型集合名称 |
| `files` | 非空数组，覆盖本次完整必要文件集合 |
| `component` | 组件角色，如 `diffusion_model`、`text_encoder`、`vae`、`checkpoint`、`lora` |
| `filename` | 单个安全文件名，不含路径、查询参数或内部 `.part` 后缀 |
| `directory` | 相对 `--comfy-root` 的 POSIX 目录，不允许绝对路径、空段、`.`、`..` 或反斜杠 |
| `precision` | 完整精度／量化标签，如 `bf16`、`int8_convrot`；索引等不适用时用 `not-applicable` |
| `url` | 经核实的 `https://cnb.cool/.../-/lfs/<sha256>?name=<filename>` 稳定入口 |
| `size_bytes` | 来源核实所得的正整数字节数 |
| `sha256` | 64 位小写内容摘要 |
| `source_verification` | 原来源、CNB 文件页、核实时间及结构化证据 |

第一版将 `size_bytes` 与 `sha256` 设为执行必需字段，以保证已有文件验证、目标去重、续传身份和最终完整性；未知时不能发布正式清单。

`source_verification` 必须包含：

- `original_url`：用户原始核对地址，无凭据；
- `cnb_file_url`：核实过的公开 CNB 文件页；
- `verified_at`：带时区的 ISO 8601 时间；
- `evidence`：跨平台输入使用 `method: sha256`，并让 `original_sha256`、`cnb_sha256` 都等于条目摘要；原输入本身就是 CNB 时可用 `method: cnb-lfs-sha256`。

可补充 `source_repo`、固定 `revision`、`repo_path`、`cnb_commit`、页面显示大小及入口探测结果。只记录实际取得的数据。

同一目标在多份清单中重复出现，只有组件、精度、大小和 SHA-256 全部一致时才能去重。目标相同而内容不同须在写入前终止。

先在临时结果中验证完整组件集合和全部字段，再原子替换单个正式清单；多个清单先全部验证再发布。示意占位符不能保存在会被扫描的 `*.models.json` 中。

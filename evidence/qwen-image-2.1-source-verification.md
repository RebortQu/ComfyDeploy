# Qwen-Image-2.1 基础版来源核验报告

核验日期：2026-10-20（Asia/Shanghai）。  
状态：**三个必要组件均通过来源身份和下载入口核验。**

## 选择结果

输入为 `qwen2.1.txt` 中的官方模板，用户没有另行指定精度。官方基础用途候选包含 BF16、INT8，文本编码器另有 W4A8；按既定规则选择三个未量化 BF16 组件。Turbo、Prompt Enhancer、ControlNet 和 Turbo LoRA 属于其他用途，未加入本清单。

原来源为 Hugging Face 官方仓库 `Comfy-Org/Qwen-Image-2.1`，元数据 revision：`a8342359c61979b06a8dafb1a47991fe1f30e994`。完整响应见 [qwen-image-2.1-hf-metadata.json](qwen-image-2.1-hf-metadata.json)。摘要是官方 API 提供的 LFS SHA-256，不是本轮完整下载后重新计算的摘要。

| 组件 | 文件 | 字节数 | 原来源与 CNB 一致的 SHA-256 |
| --- | --- | ---: | --- |
| 扩散模型 | `diffusion_models/qwen_image_2.1_bf16.safetensors` | 14,230,280,616 | `89f4158d066cc33906a199fca85634f766892dd78f49b6698dabf187ac86c4bc` |
| 文本编码器 | `text_encoders/qwen3vl_8b_bf16.safetensors` | 17,534,334,616 | `68bdc82bc1b66851162ae656225e7e2068166b603db19bd5d5a3b90eb12669a9` |
| VAE | `vae/qwen_image_2.1_vae_bf16.safetensors` | 675,509,688 | `bb21f7473051e1ac368515dd3f2e15cd44d7a11748ee8823e1ddca3e4876b7c9` |

## CNB 核实路径

git-cnb 的 `download` 不提供只列模型元数据、LFS OID 或只输出入口的能力；为避免下载大型模型，先尝试 CNB Contents API。该 API 返回 HTTP 401，原始响应保存在 [qwen-image-2.1-cnb-content-initial.json](qwen-image-2.1-cnb-content-initial.json)。

用户随后明确指出应访问公开 CNB `blob` 文件页。三个文件页均可匿名打开，并分别显示文件大小、SHA-256 和“点击下载”的 `/-/lfs/<sha256>?name=<filename>` 入口：

| 组件 | CNB 文件页提交 | 页面显示大小 |
| --- | --- | ---: |
| 扩散模型 | `5723d3d39ef732d3587bdd2a8da25b0f1b3ed715` | 13.25 GiB |
| 文本编码器 | `444f11597eae3895985f23d846e5fda6a68c4b9d` | 16.33 GiB |
| VAE | `8150226f50722886a275fa08e7b1fdf961732502` | 644.22 MiB |

三个页面显示的 SHA-256 与 HF 官方 LFS SHA-256 逐项一致。此前 API 401 只说明 Contents API 需要登录，不能扩大解释为公开文件页或 LFS 下载不可用。

## 下载入口小范围验证

对三个稳定 CNB LFS 地址分别请求 `Range: bytes=0-4095`，未下载完整模型。三项均返回：

- HTTP 206；
- `Content-Type: application/octet-stream`；
- 4,096 字节响应；
- `Content-Range` 总大小分别为 `14230280616`、`17534334616`、`675509688`，与原来源一致；
- 首段不是 HTML 错误页或 Git LFS 指针。

入口会重定向到 `lfs.cnb.cool` 的对象地址；正式清单保存可重新解析的 `cnb.cool/.../-/lfs/...` 地址，没有保存临时重定向 URL。

## 结论边界

三组件的版本、用途、路径、精度、字节数、LFS SHA-256 和稳定下载入口均已核实，可以生成正式清单 [qwen-image-2.1-bf16.models.json](../model-info/qwen-image-2.1-bf16.models.json)。

本轮没有完整下载约 30 GiB 的模型文件，也没有在本地重新计算完整文件 SHA-256，没有执行 ComfyUI 推理。小范围入口验证和双来源 LFS 摘要匹配不能表述成完整下载或推理通过。

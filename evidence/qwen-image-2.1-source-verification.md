# Qwen-Image-2.1 基础版来源核验报告

历史核验日期为 2026-10-20（Asia/Shanghai）。当时记录了三个必要组件的 CNB 文件页和下载入口。

## 选择结果

输入为 `qwen2.1.txt` 中的官方模板，用户没有另行指定精度。官方基础用途候选包含 BF16、INT8，文本编码器另有 W4A8；按既定规则选择三个未量化 BF16 组件。Turbo、Prompt Enhancer、ControlNet 和 Turbo LoRA 属于其他用途，未加入本清单。

输入模型仓库为 Hugging Face `Comfy-Org/Qwen-Image-2.1`。

| 组件 | 文件 |
| --- | --- |
| 扩散模型 | `diffusion_models/qwen_image_2.1_bf16.safetensors` |
| 文本编码器 | `text_encoders/qwen3vl_8b_bf16.safetensors` |
| VAE | `vae/qwen_image_2.1_vae_bf16.safetensors` |

## CNB 文件页记录

现行操作见 [CNB 来源规程](../model-management/references/cnb.md)。本次历史查询的 [Contents API 原始响应](qwen-image-2.1-cnb-content-initial.json)为 HTTP 401。

| 组件 | CNB 文件页提交 | 页面显示大小 |
| --- | --- | ---: |
| 扩散模型 | `5723d3d39ef732d3587bdd2a8da25b0f1b3ed715` | 13.25 GiB |
| 文本编码器 | `444f11597eae3895985f23d846e5fda6a68c4b9d` | 16.33 GiB |
| VAE | `8150226f50722886a275fa08e7b1fdf961732502` | 644.22 MiB |

## 下载入口探测记录

对三个稳定 CNB LFS 地址分别请求 `Range: bytes=0-4095`，未下载完整模型。三项均返回：

- HTTP 206；
- `Content-Type: application/octet-stream`；
- 4,096 字节响应；
- `Content-Range` 总大小分别为 `14230280616`、`17534334616`、`675509688`；
- 首段不是 HTML 错误页或 Git LFS 指针。

## 结论边界

当时记录了三个组件的版本、用途、路径、精度和 CNB 稳定入口。正式清单的历史路径为 `model-info/qwen-image-2.1-bf16.models.json`。

本轮没有完整下载约 30 GiB 的模型文件，也没有在本地重新计算完整文件 SHA-256，没有执行 ComfyUI 推理。

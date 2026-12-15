# CNB 模型文件查找与核验

本文件说明如何定位 CNB 文件页、取得替换链接，以及为下载清单记录 CNB 下载参数和探测入口。

## 1. 生成候选文件页

对 Hugging Face 模型的单文件链接，保留仓库所有者、仓库名、ref 和相对文件路径。

| 部分 | 处理方式 |
| --- | --- |
| 固定域名和仓库前缀 | `https://huggingface.co/` 改成 `https://cnb.cool/ai-models/` |
| 固定路由 | 仓库后的 `/resolve/` 或 `/blob/` 改成 `/-/blob/` |
| 每个文件的变量 | `<owner>/<repo>`、`<ref>`、`<path>` 保留原值，包括大小写和路径编码 |

以下 PowerShell 中每次只改 `$originalUrl`，填写从模板中提取的单文件地址。如果复制来的 Markdown 写成 `https\://`，先去掉冒号前的反斜杠。替换只作用于路由段，文件路径里同名的目录照原样保留。

```powershell
$originalUrl = 'https://huggingface.co/Comfy-Org/Qwen-Image-2.1/resolve/main/text_encoders/qwen3vl_8b_bf16.safetensors'
$originalUri = [uri]$originalUrl
$fileRoute = [regex]::Match($originalUri.AbsolutePath,
    '^/(?<repo>[^/]+/[^/]+)/(?:resolve|blob)/(?<ref>[^/]+)/(?<path>.+)$')
if ($originalUri.Scheme -ne 'https' -or $originalUri.Host -ne 'huggingface.co' -or
    $originalUri.UserInfo -or -not $fileRoute.Success) {
    throw '需要一个 Hugging Face 模型的 HTTPS 单文件链接。'
}
$repo = $fileRoute.Groups['repo'].Value
$ref = $fileRoute.Groups['ref'].Value
$path = $fileRoute.Groups['path'].Value
$cnbFileUrl = 'https://cnb.cool/ai-models/{0}/-/blob/{1}/{2}' -f $repo, $ref, $path
$cnbFileUrl
```

示例输出为 <https://cnb.cool/ai-models/Comfy-Org/Qwen-Image-2.1/-/blob/main/text_encoders/qwen3vl_8b_bf16.safetensors>。

- Hugging Face 仓库地址可直接用同样的域名前缀改写到 CNB，再在 CNB 浏览目录。模板给出单文件链接时逐个改写。ModelScope 等其他来源先用输入识别仓库和相对路径，再在 CNB 搜索。用户给出 CNB 文件页时直接打开。
- 如果网页工具无法直接打开候选地址，可从 CNB 的公开组织页进入对应仓库，沿指定 ref 和目录点到同一个文件页，再按名称、页面文本和链接确认候选。
- 候选在指定 ref 下返回 404 或明确提示文件缺失时，打开对应 CNB 仓库，检查公开分支和文件目录。如果文件只出现在别的 ref，先记录实际位置，待用户确认版本后用对应地址重新核验。
- 任何自动映射结果都需要打开候选页。查看文件名、页面说明和链接中的仓库、ref 与路径。登录提示、无文件信息的通用页面、HTTP 401／403、超时或网络失败均归为当前无法核实。Contents API 的 HTTP 401 仅限该接口的认证状态，继续检查公开文件页。

## 2. 获取 CNB 下载链接

从对应 CNB 文件页复制「点击下载」的完整链接。**仅获取或替换模型链接时，复制链接即可，无需任何其他检查。**

## 3. 核验下载入口

本节仅用于生成或复查可执行下载清单。对页面上复制的完整稳定链接执行以下命令，每个入口最多读取 4,096 字节。

```powershell
$downloadUrl = '粘贴该文件页的稳定 LFS 入口'
python -B -c "import json, sys; sys.path.insert(0, 'cloud-deploy/scripts'); from model_batch import HTTPTransport; print(json.dumps(HTTPTransport().probe_entry(sys.argv[1])))" $downloadUrl
```

在项目根目录运行。程序检查 HTTPS 跳转、HTTP 206、`Content-Range`、响应长度，并识别 HTML 错误页和误返回的 LFS 指针文本。将报告中来自 `Content-Range` 的总字节数填入清单的 `size_bytes`，并记录探测时间。

如果终端返回 `WinError 10013`，说明连接在取得 HTTP 响应前被拒绝。可使用同一稳定下载链接已有的成功 HTTP 206 记录，从该记录的 `Content-Range` 取得总字节数。`entry_probe.checked_at` 保留原探测时间，`verified_at` 填本次来源核验完成时间。没有可用记录，或当前服务明确返回入口异常时，停止生成清单。云端实际下载前仍须运行现场 `--dry-run`。

已有一个或多个待复验的 JSON 时，可批量检查全部入口。命令固定，最后的路径换成本次清单文件或目录。每个入口最多读取 4 KiB，并把响应中的精确字节数与 JSON 比较。成功报告包含稳定入口、摘要和本次在线探测时间。

```powershell
python -X utf8 -B cloud-deploy/scripts/model_batch.py verify-sources cloud-deploy/artifacts/model-info
```

`verify-sources` 只读取清单与公开 HTTPS 响应，可在没有 ComfyUI 的 Windows 或 Linux 环境运行。Linux 上使用 `python3`。报告的 `verified_at` 是这组探测的完成时间。将报告写入清单时，用该时间填写 `entry_probe.checked_at`。当前终端返回 `WinError 10013` 时，可在已有 CNB 网络访问权限的终端运行。

将输入链接、CNB 文件页、稳定入口、下载参数和入口探测记录按 [清单格式](manifest-format.md)保存，使用 `cnb-lfs-sha256`。临时 CDN 重定向地址与访问凭据只用于当次请求。

## Linux 联网验收样本

部署目录中的 `tests/run-linux-validation.sh` 使用 Qwen-Image-2.1 镜像仓库在提交 `3e28b049dd0b58415778da6b481dc5556d4ef5e1` 的公开 `.gitattributes`。固定大小为 1,519 字节，SHA-256 为 `11ad7efa24975ee4b0c3c3a38ed18737f0658a5f75a0a96787b576a78a023361`。该固定样本用于检验 `aria2c` 的实际 HTTPS 下载和内容校验。 [原始文件](https://cnb.cool/ai-models/Comfy-Org/Qwen-Image-2.1/-/git/raw/3e28b049dd0b58415778da6b481dc5556d4ef5e1/.gitattributes)

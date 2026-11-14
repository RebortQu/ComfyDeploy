# git-cnb 项目内验证

核验日期：2026-10-20。

- 来源：`https://cnb.cool/looc/git-cnb`
- 项目源码：`tools/git-cnb/`
- 固定版本：官方 release `1.2.3`
- 固定提交：`c30e7f568f201babc49b49f6274c5e3721d32e4c`
- Windows 产物：`tools/bin/git-cnb.exe`
- 下载记录：`tools/bin/git-cnb.download.json`
- 本地文件大小：25,842,176 字节
- 本地 SHA-256：`097ef9c94dec6ec4e934ee58508527936b795358ce040907eb10429255767fd3`

产物来自项目官方 HTTPS release，主帮助、`version` 和 `download --help` 均可运行。`version` 输出的 Git Commit 与固定提交一致，但其 `Version:` 文本为空，因此 `1.2.3` 依据 release 标识记录，不把二进制内嵌版本字段表述为已验证。未取得发布者独立签名或校验和，本地摘要只证明当前收到的字节。未执行项目安装脚本，未修改全局 shell 或 Git 配置。

| 能力 | 结论 |
| --- | --- |
| 指定版本读取目录 | 内部 `GetContent` 接受 ref；未发现独立只列目录的 CLI |
| 文件路径、大小、LFS OID | 初始源码结构含 Path、Type、Content、LfsDownloadUrl、Size；没有面向用户的 LFS OID 导出 |
| 不下载大模型只取得入口 | `download` 取得 LFS URL 后继续下载；没有仅输出 URL 的参数 |
| 结构化输出 | 全局存在 `--json`，搜索支持 JSON；`download` 实现未据此导出元数据 |

匿名调用 `api.cnb.cool` 的仓库搜索和 Contents API 返回 HTTP 401。公开 `cnb.cool/.../-/blob/...` 文件页可匿名访问，并显示 LFS SHA-256、大小和下载入口；Qwen-Image-2.1 三个文件已通过此路径核实。因此 API 401 是接口认证限制，不是公开文件或 LFS 下载不可用。

源码详细审阅最初针对当时主分支 `c38e8802585af1f999c8afeea112fbd62f9b59bb`；部署随后固定到 release 对应提交。固定版帮助已验证，未完成两个提交的逐行差异审计，此边界不影响本项目将 git-cnb 限定在已实测能力内。

# CNB 工具适配

项目内工具位于仓库根目录 `tools/git-cnb/`，Windows 产物位于 `tools/bin/git-cnb.exe`。本项目固定版本和验证结论见根目录 `docs/git-cnb-validation.md`。

当前验证范围：git-cnb 的 `download` 能读取指定 ref 后下载文件，但没有独立的目录元数据、LFS OID或“只输出下载入口”命令；不要为取得链接调用它下载整个大模型。全局 `--json` 也不代表 `download` 提供模型元数据 JSON。

处理顺序：

1. git-cnb 已明确支持的能力直接使用；
2. 缺少的只读元数据尝试 CNB 官方接口或 Git 元数据；
3. 接口要求登录而公开文件页可访问时，读取 `https://cnb.cool/<repo>/-/blob/<ref>/<path>`；
4. 从页面核对 SHA-256、显示大小、文件提交和“点击下载”LFS 入口，再对入口做小范围请求。

不能把 Contents API 的 HTTP 401 扩大解释成公开仓库、文件页或 LFS 入口均不可用。只有所有允许路径都无法取得必需证据时才终止。

固定内容地址形如 `https://cnb.cool/<repo>/-/lfs/<sha256>?name=<filename>`。请求可能重定向到临时 `lfs.cnb.cool` 对象地址；清单保存前者，不保存重定向后的临时地址。

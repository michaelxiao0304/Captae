# Instagram 多图帖解析修复（ub-mode）

## 复现与原因

用户链接：`https://www.instagram.com/p/Dgf9e4AmHar/`，一组 10 张图片。分享查询参数 `evlk` 由既有 URL 规范化逻辑移除，不影响帖子 ID。现网任务正确选择 AWS，执行端返回 `unsupported_media`。

AWS 隔离目录复现：gallery-dl 1.32.21 的游客请求被重定向到登录页；公开主页面没有素材结构。公开嵌入页明确声明 `GraphSidecar`，其完整素材位于 `ServerJS` 脚本内转义的 `contextJSON` → `gql_data.shortcode_media.edge_sidecar_to_children`。既有代码只尝试把整个 script 当 JSON 解码，漏掉此包装，随后为避免把封面冒充图集而返回 `unsupported_media`。yt-dlp 2026.11.23 能找到 10 个图片项，但逐项返回没有视频格式，不适合代替图集解析。

## 修复与验证

1. 阅读交接、设计与 ub-mode 指引；只读核对两端任务状态，并在 AWS 临时目录使用原工具复现，没有接入账号 Cookie 或修改正式任务。外部工具文档只作辅助，根因以当前服务器实际响应和源码为依据。
2. 先新增混合图/视频包装回归测试，观察包装脚本返回 `unsupported_media` 的失败，而纯 JSON 结构正常。
3. `api/media.py` 增加对包装脚本里 `contextJSON` 的 JSON 解码，复用已有 `meta_post` 的帖子 ID 核对和完整素材列表处理；不执行 JavaScript。格式损坏、缺少素材、其他帖子仍被拒绝。未改核心 Rust、CLI、下载工具版本、客户端接口和收费逻辑。
4. 本机 90 项 API 回归（89 通过，1 项原有可选真实 CLI 测试跳过），包括国内/海外 HTTP 转发与计费；AWS 隔离候选解析与完整 Engine.probe 均返回同帖 10 张图片。
5. 本次无 UI、翻译或依赖变更。crapper/dryer/mutator 工具不可用，未宣称执行；用针对性失败回归、完整 API 检查和真实来源验证替代。

6. 两端独立发布目录均通过 90 项 API 回归，校验 67 文件哈希，确认无活动任务并备份数据库后部署 `instagram-baace5e`。服务 active、NRestarts=0；阿里云原站点配置和证书哈希不变。
7. 隔离 Chrome 从公网网页提交用户原始含 `evlk` 链接：展示 10 张有效缩略图，多选全部后 10 项原位显示已下载；图片 DOM 和预览请求数保持不变。实际下载 ZIP，验证 `1.jpg` 至 `10.jpg` 全部为 JPEG、CRC 完整，解压文件合计 14,379,793 字节；浏览器无页面错误，生产收费保持关闭。浏览器初次脚本使用字符串断言被现有 CSP 拦截，改为显式函数后测试通过，未放宽 CSP。
8. 按浏览器记录的确切任务 ID、所有者和请求标识清理本轮 2 个阿里云任务及 2 个 AWS 委托任务、媒体和测试会话；用户原失败任务保留。AWS 隔离候选文件和本机临时 ZIP 已删除，正式版本与回滚备份保留。
9. 修复提交 `baace5e`，验证与部署记录另行提交，推送到用户指定的 `codex/wechat-miniapp` 分支；用户未提交的小程序配置和 `.archify/` 保留。完整部署/回滚位置见 `api/deploy/OPERATIONS.md`。

## 分享短链域名循环修复（ub-mode）

1. AWS 使用原 `NoRedirect` 行为逐跳复现两条 `/share/`：不带 www 的地址返回 301 到 www；www 地址返回 302 到真实 `/p/` 帖子。原 `source_url` 在每次跳转时都删掉 Instagram 短链的 www，重复请求同一地址，五次后返回 `unavailable`。普通 `/p/` 路径本已保留 www，因而可解析；查询参数不是根因。
2. 先编写 www/裸域两跳回归，以及 `/share/`、`/share/p/`、`/share/reel/` 规范化测试，实际观察循环失败与六个域名断言失败。
3. 仅修改 `api/worker.py` 一行，Instagram 分享短链与 Threads 一样使用 www 规范域名。既有逐跳地址校验、解析、下载、鉴权及计费逻辑不变；新增测试覆盖用户两个短链和跳转参数清理。
4. 本机 92 项 API 回归，91 通过，1 项原有可选 CLI 测试跳过。AWS 临时目录的候选 Engine 实测：`BCRKn5JQBB` → `DgfZXNkk2hG`（5 图）；`BAYhzVMHOH` → `DghnW-fDZ2Z`（11 图、4 视频）；对照直链 `DftMZimlcza` 返回 4 图。
5. SSH 管理会话过期后使用用户已提供的登录方式重新建立连接；未更改账号或 SSH 配置。未改 UI、Rust、依赖、工具版本或服务器配置。crapper/dryer/mutator 工具仍不可用，验证使用上述回归与真实响应。

6. 两端候选各通过 92 项回归，校验 67 个文件，确认无活动任务、备份数据库后发布 `instagram-share-5a71453`；服务稳定、无异常重启，原配置与证书哈希一致。
7. 通过真实公网网页分别提交两条原短链，素材数量与 AWS 验证一致。第一条实际下载第 1、5 张 JPEG，ZIP 合计 2,232,397 字节；第二条实际下载第 1 张 JPEG 与第 6 项 MP4，ZIP 合计 3,728,777 字节，视频 FFprobe 确认为 H.264、6.533333 秒。两份 ZIP 的目录与 CRC 完整；对照直链仍识别 4 图。浏览器无页面错误，生产收费保持关闭。
8. 仅按确切 ID、测试所有者、请求标识清理本轮 3 个阿里云任务和 3 个 AWS 委托任务及测试文件/会话；隔离候选代码、临时 ZIP 已清理，原数据与账本保留。
9. 修复提交 `5a71453`，记录补充后推送到用户指定的 `codex/wechat-miniapp` 分支，保留本地未提交的小程序配置和 `.archify/`。

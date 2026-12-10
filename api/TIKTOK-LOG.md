# TikTok 接入记录

日期：2026-12-11，分支 `codex/wechat-miniapp`。沿用 ub-mode；crapper/dryer/mutator 未提供，使用行为测试、真实引擎和代码检查验证。

## 实现与复用

- 用户样例 `https://vt.tiktok.com/ZSGNEXrxn/` 在 AWS 展开为 `https://www.tiktok.com/@realmadrid/video/7717461159133203734`。现有 Captae CLI 已能解析 16 秒视频、1080p/720p/576p 选项，并下载 MP4；原阻挡点是 API 的来源白名单未包含 TikTok。
- `worker.py` 增加 TikTok 视频/图集地址和 vt/vm/www 的短链形式。每次跳转继续经过原白名单校验，拒绝任意外站、内网地址、主页和直播。阿里云在联网之前按原有分流逻辑把任务交给 AWS，短链展开也在 AWS，不增加客户端接口或客户端来源直连。
- 视频复用 Captae CLI → yt-dlp、原有画质选择、FFmpeg 手机兼容处理与首帧预览。图集复用已安装的 gallery-dl、原有图片下载/格式处理/预览；关闭 TikTok 背景音乐与封面提取，避免它们被当作帖子素材。
- 实测发现原 CLI 的 MP4 偏好会优先取 H.264（此帖只有 576×1024），即使所选 1080p 的 H.265 存在。TikTok 调用改为原格式下载，再交给既有 `compatible_video` 转成 H.264/AAC；不修改 CLI/Rust 或其他平台策略。视频预览优先复用原 CLI 的受限样片生成首帧，失败仍可使用现有封面后备。
- `media.py` 增加 TikTok CDN 白名单，按精确帖子 ID 过滤 gallery 元数据，不接受关联帖或缺失 ID 的素材。原 48 项、190 MiB 上限、文件归属、预览鉴权、token 与小程序付款门禁继续使用。
- 网页平台行和小程序说明加入 TikTok；各端继续使用原 API、选择和保存逻辑。未改 Rust、CLI、下载器版本、Nginx、微信登录、收费配置或客户端服务地址。

## 初步验证

- 先新增 5 个后端测试，复现 `unsupported` 与缺少 TikTok CDN；接入后全部通过，涵盖短链、规范化、恶意跳转、原帖匹配、音频过滤与本地 worker 隔离。
- 原双服务 HTTP 测试新增 TikTok，覆盖免费/收费两种模式下的预览、分批选择、鉴权、Range 与 AWS 委托。
- 本机 Python 103 项（102 通过，1 项原有可选 CLI 测试跳过）；网页/小程序 Node 21 项，网页 TypeScript/构建、桌面 TypeScript/演示构建、i18n 检查通过。
- AWS 原引擎隔离目录：用户视频解析与下载成功；gallery-dl 解析下列 NASA 图集得到 5 张图片。此初步验证不是公网全链路或真机相册验收。

## TikTok 真实用例

| 用例 | 分享链接 | 预期 |
| --- | --- | --- |
| TT-01 | `https://vt.tiktok.com/ZSGNEXrxn/` | 皇马公开短视频，短链经 AWS 展开；选择清晰度、首帧与音视频文件 |
| TT-02 | `https://www.tiktok.com/@nasa/photo/7701866987609197837` | 5 张图片，完整图集、首尾原图和逐张保存；不混入背景音乐 |

后续复测仍需保留既有 `tests/LIVE-SOURCES.md` 的 6 条 IG/X 用例。来源限制或网络失败需如实记录，不能当成原帖删除。

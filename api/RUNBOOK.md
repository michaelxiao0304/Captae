# 微信小程序下载服务

小程序接受帖子链接或完整分享文案。用户先读取链接，选择素材或清晰度，再把服务器准备好的文件保存到相册。原生客户端位于 `miniapp/`。服务端位于 `api/`，面向 macOS 和 Linux 单机部署。

小程序通过微信自动登录后免费使用。控制台开关仅影响网页新任务，详见[网页 Token 与控制台](BILLING.md)。

正式发布前的待办、平台验收范围与分工见 [上线清单](LAUNCH-CHECKLIST.md)。

## 浏览器验证入口

打开 [存图咪](https://techsync.cn/)，粘贴帖子链接或分享文案，点击「读取链接」，点击缩略图勾选或取消，支持选择一项或多项，再点击「下载所选素材」。包含视频时，此时才弹出清晰度选择。文件就绪后原缩略图显示「已下载 · 点击保存」，不能再次选择；点击可保存到手机或下载到电脑，也可继续选择未下载的素材。多图可逐张下载，支持文件分享的手机也可打开系统保存菜单。支持图片预览、原始 GIF 动画保留、MP4 视频、最近任务、刷新后继续查看与错误提示。手机保存使用浏览器下载和系统分享菜单，不调用微信相册 API。

页面源码在 `web/`，浏览器适配层在 `api/browser.py`。它复用现有任务 API、下载引擎和国内/海外分流，仅增加独立浏览器身份：随机用户标识与 HttpOnly / SameSite=Strict cookie，无需微信登录；不同浏览器不共享任务。会话 24 小时、任务文件约 1 小时。POST 要求同源和专用请求头，不允许跨站调用；原 `/v1/` 微信接口保持原鉴权。网页仅在阿里云 API 通过 `CAPTAE_WEB_HOSTS=101.132.60.65,techsync.cn` 开启，AWS 不开启匿名网页入口。

域名首页自动跳转至 [下载页](https://techsync.cn/captae/)，网页通过同源的 `/captae/api/` 访问服务。原 IP 首页保留给已有应用。IP 与域名使用各自的浏览器会话，原 IP 下的最近任务不会出现在域名下。请使用 HTTPS 入口提交分享链接、token 和管理凭据。

单文件与 ZIP 都流式返回，ZIP 不压缩已经压缩的媒体，不在阿里云缓存海外文件。电脑下载和手机 HTTP 回退不在 JS 中缓存整组素材；手机 HTTPS 的系统文件分享会在用户打开保存弹层后，临时加载当前单个文件，关闭弹层时释放。GIF 不再截为一张 JPEG；PNG/APNG 保留原文件，其他格式仍按现有转换逻辑交付。X 等平台若以 MP4 提供动画，则下载到的是保持动画的 MP4。

实际结果：B 站公开动态 JPEG、31 帧 GIF、两段视频，小红书 9 图 ZIP 和用户提供的台球视频，X 多图、动画 MP4、图文混合帖和视频，以及此前的 Instagram Reel、Threads 18 图 ZIP 均已从公网下载并校验。此前失败的 B 站和小红书样例已通过下述备用解析恢复；两条 X 旧样例仍涉及来源失效，无法据此恢复已不可访问的素材。以上是明确样例的验收，不代表所有平台内容和所有清晰度均可下载。具体链接、字节数、原配置校验及回滚见 [部署记录](deploy/OPERATIONS.md)。

读取阶段由执行侧生成 JPEG 缩略图，通过带身份检查的 `/v1/jobs/{id}/previews/{n}` 交付；海外预览仍经阿里云流式返回。图片保留正式下载格式；视频尝试对最多 8 MiB 的媒体前缀提取第一帧。单视频解析没有直链时，复用原 CLI 的 `download --sample 0.5`，在独立任务目录内取样，限时 45 秒，只接受不超过 8 MiB 的视频输出。样片大小参数是原引擎的估算目标，不是网络字节硬上限；样片在任务结束后删除。取帧失败时使用平台封面，仍不可用时显示预览不可用，不影响正式下载。JPEG 生成最多 3 路并发、90 秒预算，单张不超过 512 KiB。原素材地址不会下发到网页。

手机端的主操作为「保存到手机」：可信 HTTPS 且支持文件分享时，先准备单个文件，再由用户点「打开系统保存菜单」，避免 Safari 的点击激活在等待下载期间过期。分享取消不会显示已保存；系统分享完成也仅提示在相册确认。HTTP IP 或不支持分享时显示可长按的原图、原视频播放器和打开/下载按钮。**网页不能自动指定 iOS/安卓相册目录**，保存位置仍由系统菜单、浏览器和用户决定；视频文件接口支持单段 Range（含 AWS 转发），供手机原生播放器使用。PC 继续用浏览器默认下载位置。

可重复浏览器测试见 [web/TESTING.md](../web/TESTING.md)。

没有找到图片（含 GIF 等动图）或视频时，任务返回 `no_media`，两端提示「未发现可下载的图片、动图或视频，请尝试其他链接。」，不显示素材、清晰度或下载/保存入口。标题、时长、封面本身不算可下载视频；单视频需有画质/高度、解析器的视频直链或经过校验的样片。音频、文档不会按图片交付。缩略图生成失败不等于没有媒体：已确认的图片、GIF、视频仍可下载。网络失败、来源登录要求等继续显示各自错误，不统一伪装成无媒体。

### B 站与小红书解析路径

B 站视频仍优先交给 Captae CLI；在 CLI 无法读取页面时，`api/bilibili.py` 才尝试公开移动页与播放接口。按当前视频 ID 核对元数据、列出分 P，再获取对应 CID 的公开音视频轨；下载复用原来的域名校验、大小/超时限制和 FFmpeg 兼容处理。会员标记、试看片段、视频 ID 不符及非法分 P 会被拒绝。多分 P 链接按选中段自动选择最高可用清晰度；带 `?p=2` 等具体分 P 的链接才列出该段实际返回的清晰度，避免把第一段的选项套到其他段。未配置 B 站登录状态，不承诺会员或登录后才开放的清晰度。

小红书分享链接保留原有的分享校验参数，使用移动网页获取公开笔记，兼容移动页的 `noteData.data.noteData` 与原桌面页的 `noteDetailMap`。移动页笔记 ID 必须与链接一致；图片、实况视频片段及视频笔记继续交给现有图集下载和转换流程。没有新增登录页面，也不读取维护者浏览器中的平台账号。

## 在 Mac 上运行

从仓库根目录执行以下命令。使用 Python 3.12、仓库指定的 Rust 工具链、FFmpeg（含 ffprobe）和 aria2c。服务端使用独立的 Captae CLI 可执行文件，Mac 上可以直接从源码构建。Node 18 或更高版本用于运行客户端测试。

```sh
cargo build --locked --release -p captae-cli
python3.12 -m venv api/.venv
. api/.venv/bin/activate
python -m pip install -r api/requirements.txt yt-dlp
export CAPTAE_BIN="$PWD/target/release/captae"
python api/server.py local
```

在微信开发者工具导入仓库下的 `miniapp/`，使用开发版模拟器。在本地设置中允许调试未登记的域名，临时将 `miniapp/config.js` 的 `apiBase` 清空。模拟器会访问 `http://127.0.0.1:8787`。本地模式把所有请求视为同一个调试用户，只供本机模拟器使用。可以通过 `--port` 和 `simulatorBase` 同步更换端口。本机调试结束后将 `apiBase` 恢复为 `https://techsync.cn`，重新启用域名和证书校验。

## 当前的阿里云分流与 AWS 下载服务

小程序默认使用 `https://techsync.cn`。微信公众平台「开发 → 开发设置 → 服务器域名」中，request 和 downloadFile 两项均填该地址，不加端口、`/captae/` 或 `/v1/`。维护者已确认两项配置完成。开发者工具保持 `urlCheck: true`，重新编译后验证登录、预览与下载。

DNS 将 `techsync.cn` 解析到阿里云 `101.132.60.65`。小程序客户端自动拼接 `/v1/`。阿里云 API 校验身份、保存任务，根据分享链接域名分流。

| 来源 | 执行位置 |
| --- | --- |
| B 站，包括 `b23.tv` 短链、移动站和动态链接 | 阿里云本机 Captae CLI / 下载工具 |
| 小红书，包括 `xhslink.com`、`xhslink.cn` 短链 | 阿里云本机 Captae CLI / 下载工具 |
| 抖音，包括 `v.douyin.com` 短链、视频和图文直链 | 阿里云本机展开短链、解析公开分享页、生成预览并下载 |
| 直播吧移动站公开短视频，仅网页版 | 阿里云本机读取文章中的腾讯云播放器，生成首帧并按所选清晰度下载。支持范围和实测见[直播吧记录](deploy/ZHIBO8.md) |
| 微博公开图片，包括 `weibo.com/<用户号>/<帖子编号>`、`m.weibo.cn/detail/` 和 `m.weibo.cn/status/` | 阿里云本机通过 gallery-dl 读取指定正文，只下载其中的原图 |
| X、Instagram、Threads、TikTok | 经校验证书的 HTTPS 委托 AWS 下载（含短链展开）；文件经阿里云流式返回 |

小程序继续使用原有任务路径和任务 ID。任务响应增加可选的 `progress`，客户端无需持有 AWS 地址。阿里云本地 worker 和 AWS relay 分别处理各自队列，AWS 不可用时本地队列仍可处理。海外媒体文件不在阿里云重复落盘。

解析与下载各自排队，可同时运行。微信需登记 socket 合法域名 `wss://techsync.cn`，小程序使用 `/v1/events`，同源网页使用 `/captae/api/events`。实时服务不可用时继续通过 HTTP 查询任务。服务安装、并发参数、回归与回滚见[调度与实时进度](deploy/PROGRESS.md)。

小程序从 `0806ebf` 起在输入框下说明当次境外处理。用户点击「同意并读取链接」时，随 `POST /v1/jobs` 一次提交 `overseasConsent: true`，无需弹窗。只有实际点击该操作的链接才带此字段。若服务端新增了客户端尚未识别的海外路由，`409 overseas_confirmation_required` 只更新当前链接的说明和按钮。等待用户点击后复用原始 `text` 与 `requestId`，切后台或改输入时忽略过期响应。国内链接和网页沿用原流程。网页 Token 开关不影响小程序。

两台机器的独立配置、密钥角色、资源限制、回滚方法与验收记录见 [部署记录](deploy/OPERATIONS.md)。此次修改 API 的路由与服务间鉴权、worker 的磁盘余量检查；Rust 核心、CLI 和下载引擎没有修改。阿里云原有站点配置、证书和应用也没有修改。微信 AppID/AppSecret 已配置到两台服务器，当前客户端身份校验由阿里云处理；开发者工具与真机上的真实微信登录仍待验收。

## 部署到提供的服务器

### iPhone 打开后提示“操作未完成”的排查记录（2026-12-03）

小程序在微信调用边界区分域名校验、证书、超时、网络、登录及相册错误。仅在初次登录或首次读取任务列表时，遇到明确的微信域名校验失败会分别等待 600 和 1,600 毫秒重试，切后台即停止。持续失败时保留手动重试。先核对出错的 API、当前 AppID 和域名配置，不能仅凭 iOS 的 `NSURLErrorDomain` 字样推断未登记。证书错误、异常响应与服务配置错误不自动重试。

保存时先取得隐私和写入相册授权。客户端按文件回执的 MIME 为 JPEG、PNG 和 GIF 指定带扩展名的本地路径，依次下载和保存，结束后清理该路径。单张图片写入异常时，在支持的微信中尝试显式指定图片类型的媒体接口。取消、权限、空间不足等问题直接停止。连续保存时跳过已经成功的项。手机系统的微信照片权限与小程序写入权限分别处理。见[真机复查步骤](MINIAPP-RELEASE-LOG.md#真机复查步骤)。

当时 IP 地址只用于电脑开发者工具。手机在发起微信登录前会明确提示需配置 HTTPS 域名；开发者工具的 IP 调试方式保持可用。iOS 不支持自签名证书，电脑开发者工具关闭域名/证书校验不能解决该 iOS 系统限制。见[微信官方网络说明](https://developers.weixin.qq.com/miniprogram/dev/framework/ability/network.html)。

12 月 3 日实测 IP 入口校验证书失败；绕过本机代理、指定阿里云 IP 并使用 `techsync.cn` 的 SNI 时，Mac 和 AWS 的公网 HTTPS 请求都被重置，HTTP 仍返回 `Non-compliance ICP Filing`。本机经代理曾收到 HTTPS 401，不能据此宣称大陆手机链路恢复。阿里云三个 Captae 服务均运行正常，本次未修改服务器配置。

2026-12-19 已完成域名切换，公网 HTTPS 和证书续期测试通过。旧版 IP 配置的排查结果仅供参考。真实登录与相册保存还需在新版本上验证。详见[域名切换记录](deploy/OPERATIONS.md#域名切换记录)。

### 新服务器配置

1. 选择一台手机能访问其 HTTPS 域名、且能够访问微信登录服务及目标平台网页和媒体 CDN 的机器。在目标操作系统构建 CLI，安装上述工具，确保工作进程的 PATH 能找到 `yt-dlp`、`gallery-dl`、`ffmpeg`、`ffprobe` 和 `aria2c`。可用 `GALLERY_DL_BIN` 指定 gallery-dl 的绝对路径。
2. 用独立非特权账号运行两个进程，共用环境变量 `CAPTAE_API_DATA` 指向私有持久化目录，worker 另设 `CAPTAE_BIN`。入口进程需从服务器的密钥配置注入 `WECHAT_APP_ID` 和 `WECHAT_APP_SECRET`。配置守护进程自动重启，并在停止 worker 时一并终止下载子进程。
3. 运行 `python api/server.py serve` 与 `python api/server.py worker`。把 HTTPS 反向代理指向 `127.0.0.1:8787`，只转发 `/v1/`，保留 Authorization 请求头。限制入口请求体至 16 KiB，并对登录入口设置速率限制。限制工作账号的磁盘、CPU、可用内存及出站访问范围，允许访问公开网页和 CDN，隔离内网服务。模拟器使用的 `local` 模式须保持在开发机。
4. 在微信公众平台登记同一个 HTTPS 域名为 request 和 downloadFile 合法域名，根据实际调用填报用户隐私保护指引，说明分享链接、任务记录与相册保存用途。将 `miniapp/project.config.json` 的 `appid` 改为实际小程序 AppID，在 `miniapp/config.js` 的 `apiBase` 填写域名，例如 `https://media.example.com`（省略 `/v1`）。正式 AppID 和服务器登录配置须匹配。AppSecret 仅在服务端配置。
5. 用体验版分别在 iOS、Android 真机验证微信登录、多图连续保存、首次相册授权、拒绝后恢复、后台返回任务列表。替换服务器只涉及上述配置、域名登记和客户端重新构建。

以上为单机模式。双机分流时，阿里云 API 和额外的 `python api/server.py relay` 进程配置 `CAPTAE_AWS_ORIGIN`、可选的 `CAPTAE_AWS_ADDRESS` 以及 `CAPTAE_RELAY_SECRET`；本地 worker 不需要这些密钥。AWS API 配置同一 `CAPTAE_RELAY_SECRET` 与 `CAPTAE_TRUST_RELAY=1`，不设置 `CAPTAE_AWS_ORIGIN`，继续运行既有 worker。环境文件仅在服务器保存，权限 `0600 root:root`。具体 systemd 模板和现网路径见部署记录。

## 请求和数据

| 请求 | 用途 |
| --- | --- |
| `POST /v1/session` | 提交 `{"code":"…"}`，服务端向微信换取用户身份，返回会话 token |
| `POST /v1/jobs` | 提交 `{"text":"分享文案","requestId":"唯一请求标识"}`，返回任务 ID。同一用户重试可复用请求标识 |
| `GET /v1/jobs`、`GET /v1/jobs/{id}` | 查询本人最近任务、状态、素材选项、清晰度和就绪文件 |
| `POST /v1/jobs/{id}/download` | 提交 `entries: [序号, …]` 与 `quality`，支持同一任务分批下载且不重复扣费。保留旧版 `entry` 参数（图集 0 表示全部）；空清晰度表示自动选择 |
| `GET /v1/jobs/{id}/files/{index}` | 获取本人任务中从 0 编号的 JPEG、PNG 或 MP4 文件 |

任务及文件请求使用 `Authorization: Bearer <token>`。令牌有效期 24 小时，客户端遇到过期会重新登录。SQLite 保存队列和任务状态。原始媒体地址只对 worker 可见。文件和任务在最后一次状态更新后一小时过期，worker 定期清理。每项任务最多 48 个素材，交付文件合计上限 190 MiB。每用户最多保留 20 个未过期任务，全站最多 200 个，阿里云统一计算本地和海外任务。默认数据目录是 `api/var/`。同一目录只启一个本地 worker 和至多一个 relay，各有独立进程锁。服务重启时，排队项会继续处理，各 worker 只恢复自己的队列：中断的解析标记失败；中断的下载保留已完成文件，未完成项可重试。

## 实现与本机验收

服务端用原工程的 `captae probe`、`captae download` 及其 yt-dlp 集成解析和下载视频。每项任务有独立的 `CAPTAE_HOME`。图集使用独立安装的 gallery-dl 或平台公开帖子正文。FFmpeg 按需转为 H.264/AAC MP4、JPEG 或 PNG。整个流程无需 AI 模型。服务端新增依赖 gallery-dl 1.32.21（GPL-2.0-only）作为外部命令运行。[gallery-dl 源码及许可证](https://github.com/mikf/gallery-dl)

| 平台 | 实际验证及待验范围 |
| --- | --- |
| B 站 | 公开动态解析出 17 个素材并下载其中一张图片，公开分 P 视频下载得到 MP4 |
| X | 单图帖和含一图一视频的混合帖已下载。同批另有视频帖返回网络错误或不可用 |
| Instagram | 公开单图和 Reel 均已下载。轮播按原帖结构保序处理，已用样例数据验证，真实多素材轮播待验 |
| 小红书 | 支持 xhslink.com 和 xhslink.cn 分享。新提供的 .cn 短链跳到具体笔记后，平台将匿名请求转到登录页，任务返回 `need_login`。图文及视频已用帖子数据验证，真实文件下载仍待验 |
| Threads | AWS 解析公开轮播、正文引用图集、GIF 贴纸、单图和单视频。真实 `/share/` 链接验证 14 张引用图片、30 个独立 GIF、941×1672 JPEG 和 960×720 H.264/AAC 视频，另核对 7 图和 18 图轮播。若原帖明确返回地区限制，任务以 `geo` 结束，详见 [Threads 记录](THREADS-LOG.md) |
| TikTok（2026-12-11） | 支持视频、图集及 vt/vm/www 短链，均在 AWS 解析下载。公网用户短链下载得到 1080×1920 H.264/AAC；5 图样例的全部预览、首尾 JPEG 与网页顺序保存通过。小程序代码完成，IDE/真机由用户后续验收；详见 [TikTok 记录](TIKTOK-LOG.md) |
| 抖音 | 阿里云按可读取视频的实际短边列出清晰度，默认最高档。仅一档时显示该档，无法确定分辨率时保留原播放源与「自动选择」。新建任务实测同一视频的 1080p、720p、576p 均可下载。旧任务不会补充选项。小程序已回放真实画质选项，未做真机保存验收。详见[抖音记录](DOUYIN-LOG.md) |
| 微博 | 用户样例的 15 张 JPEG 按原帖顺序下载，逐项对比源文件。混合帖只提取图片，缺少原图时不回退到压缩图。详见[微博原图记录](WEIBO-LOG.md) |

本机验证从 WSGI 接口发起任务，使用源码编译的 CLI 下载测试 HLS，通过 FFprobe 核验音视频轨，再用小程序的实际网络客户端读回 JPEG 与 MP4。Node 测试替代了微信登录和相册原生接口。WXML 和 WXSS 另经微信编译器验证。真机、正式微信登录及生产网络仍需在实际 AppID、域名和服务器就绪后验收。

2026-12-02 分流部署验证：B 站和小红书任务仅出现在阿里云执行队列，AWS 没有收到它们。B 站视频样例在阿里云仍遭 HTTP 412（API 返回原 CLI 的 `unsupported`）；小红书提供的短链仍返回 `need_login`，不能将这两项记为生产下载通过。Threads 图片与 Instagram Reel 经 AWS 完成下载，并通过同一阿里云公网入口取回、核验。此前表格中的本机成功记录不代表阿里云样例已经成功。

```sh
PYTHONPATH=api CAPTAE_TEST_HTTP=1 python -m unittest discover -s api/tests
PYTHONPATH=api CAPTAE_TEST_RELAY_HTTP=1 python -m unittest discover -s api/tests
node --test miniapp/tests/client.test.js
```

`CAPTAE_TEST_HTTP=1` 需要本地真实 CLI、FFmpeg 和 Node；`CAPTAE_TEST_RELAY_HTTP=1` 使用两个 HTTP 服务、独立数据库和测试引擎验证分流、委托身份、任务选择、文件流与用户隔离，不代替真实平台下载验收。

网页、小程序或 API 每次功能验收及部署前，另按 [Instagram / X 真实链接用例](tests/LIVE-SOURCES.md) 逐条验证当前有效的链接，包含正常图片/混合媒体/视频与访问受限样例。记录解析、实际文件下载、执行位置及失败原因；确认源站失效后才能退役用例。不能把限流、登录要求或解析故障当成链接失效而跳过。

# 微信小程序下载服务

小程序接受帖子链接或完整分享文案。用户先读取链接，选择素材或清晰度，再把服务器准备好的文件保存到相册。原生客户端位于 `miniapp/`。服务端位于 `api/`，面向 macOS 和 Linux 单机部署。

正式发布前的待办、平台验收范围与分工见 [上线清单](LAUNCH-CHECKLIST.md)。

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

在微信开发者工具导入仓库下的 `miniapp/`，使用开发版模拟器。在本地设置中允许调试未登记的域名，临时将 `miniapp/config.js` 的 `apiBase` 清空。模拟器会访问 `http://127.0.0.1:8787`。本地模式把所有请求视为同一个调试用户，只供本机模拟器使用。可以通过 `--port` 和 `simulatorBase` 同步更换端口。本机调试结束后恢复服务器地址；当前为 `https://101.132.60.65`，备案接入通过后改为 `https://techsync.cn`。

## 当前的阿里云入口与 AWS 下载服务

备案接入尚未通过，当前小程序默认使用临时 IP 入口 `https://101.132.60.65`，供微信开发者工具联调。它沿用阿里云原有自签名证书，需在开发者工具中开启“不校验合法域名、TLS 及 HTTPS 证书”；本机 `project.private.config.json` 已有 `urlCheck: false`。这不是可发布的正式服务器域名。

正式地址为 `https://techsync.cn`，DNS A 记录已经指向阿里云 `101.132.60.65`，域名证书也已部署。备案接入通过后，只需将 `miniapp/config.js` 的 `apiBase` 切回该域名并重新编译。两种入口均只将 `/v1/` 反向代理到 AWS `3.0.41.193:443`，AWS 再转给本机 API；图片和视频也经同一入口返回。阿里云到 AWS 始终校验证书；正式域名入口也使用可信证书。

两台机器的独立 Nginx 站点配置、证书维护、回滚方法与验收记录见 [部署记录](deploy/OPERATIONS.md)。本次没有修改 API、worker、Rust 核心或下载引擎，也没有修改阿里云原有站点配置。微信 AppID/AppSecret 已配置到 AWS，并通过微信官方接口校验；开发者工具与真机上的真实微信登录仍待验收。

## 部署到提供的服务器

1. 选择一台手机能访问其 HTTPS 域名、且能够访问微信登录服务及目标平台网页和媒体 CDN 的机器。在目标操作系统构建 CLI，安装上述工具，确保工作进程的 PATH 能找到 `yt-dlp`、`gallery-dl`、`ffmpeg`、`ffprobe` 和 `aria2c`。可用 `GALLERY_DL_BIN` 指定 gallery-dl 的绝对路径。
2. 用独立非特权账号运行两个进程，共用环境变量 `CAPTAE_API_DATA` 指向私有持久化目录，worker 另设 `CAPTAE_BIN`。入口进程需从服务器的密钥配置注入 `WECHAT_APP_ID` 和 `WECHAT_APP_SECRET`。配置守护进程自动重启，并在停止 worker 时一并终止下载子进程。
3. 运行 `python api/server.py serve` 与 `python api/server.py worker`。把 HTTPS 反向代理指向 `127.0.0.1:8787`，只转发 `/v1/`，保留 Authorization 请求头。限制入口请求体至 16 KiB，并对登录入口设置速率限制。限制工作账号的磁盘、CPU、可用内存及出站访问范围，允许访问公开网页和 CDN，隔离内网服务。模拟器使用的 `local` 模式须保持在开发机。
4. 在微信公众平台登记同一个 HTTPS 域名为 request 和 downloadFile 合法域名，根据实际调用填报用户隐私保护指引，说明分享链接、任务记录与相册保存用途。将 `miniapp/project.config.json` 的 `appid` 改为实际小程序 AppID，在 `miniapp/config.js` 的 `apiBase` 填写域名，例如 `https://media.example.com`（省略 `/v1`）。正式 AppID 和服务器登录配置须匹配。AppSecret 仅在服务端配置。
5. 用体验版分别在 iOS、Android 真机验证微信登录、多图连续保存、首次相册授权、拒绝后恢复、后台返回任务列表。替换服务器只涉及上述配置、域名登记和客户端重新构建。

## 请求和数据

| 请求 | 用途 |
| --- | --- |
| `POST /v1/session` | 提交 `{"code":"…"}`，服务端向微信换取用户身份，返回会话 token |
| `POST /v1/jobs` | 提交 `{"text":"分享文案","requestId":"唯一请求标识"}`，返回任务 ID。同一用户重试可复用请求标识 |
| `GET /v1/jobs`、`GET /v1/jobs/{id}` | 查询本人最近任务、状态、素材选项、清晰度和就绪文件 |
| `POST /v1/jobs/{id}/download` | 提交 `entry` 与 `quality`。图集传 0 表示全部，分 P 视频传解析结果中的序号。空清晰度表示自动选择 |
| `GET /v1/jobs/{id}/files/{index}` | 获取本人任务中从 0 编号的 JPEG、PNG 或 MP4 文件 |

任务及文件请求使用 `Authorization: Bearer <token>`。令牌有效期 24 小时，客户端遇到过期会重新登录。SQLite 保存队列和任务状态。原始媒体地址只对 worker 可见。文件和任务在最后一次状态更新后一小时过期，worker 定期清理。每项任务最多 48 个素材，交付文件合计上限 190 MiB。每用户最多保留 20 个未过期任务，全站最多 200 个。默认数据目录是 `api/var/`。同一目录只启一个 worker。服务重启时，排队项会继续处理，中断的进行中任务会向用户提示重新读取。

## 实现与本机验收

服务端用原工程的 `captae probe`、`captae download` 及其 yt-dlp 集成解析和下载视频。每项任务有独立的 `CAPTAE_HOME`。图集使用独立安装的 gallery-dl 或平台公开帖子正文。FFmpeg 按需转为 H.264/AAC MP4、JPEG 或 PNG。整个流程无需 AI 模型。服务端新增依赖 gallery-dl 1.32.21（GPL-2.0-only）作为外部命令运行。[gallery-dl 源码及许可证](https://github.com/mikf/gallery-dl)

| 平台 | 实际验证及待验范围 |
| --- | --- |
| B 站 | 公开动态解析出 17 个素材并下载其中一张图片，公开分 P 视频下载得到 MP4 |
| X | 单图帖和含一图一视频的混合帖已下载。同批另有视频帖返回网络错误或不可用 |
| Instagram | 公开单图和 Reel 均已下载。轮播按原帖结构保序处理，已用样例数据验证，真实多素材轮播待验 |
| 小红书 | 支持 xhslink.com 和 xhslink.cn 分享。新提供的 .cn 短链跳到具体笔记后，平台将匿名请求转到登录页，任务返回 `need_login`。图文及视频已用帖子数据验证，真实文件下载仍待验 |
| Threads | 已用真实 /share/ 链接验证公开轮播。通过文件接口取回 18 张不同的 JPEG，合计 35,447,561 字节，最大尺寸 3072 × 4096。真实视频帖仍待验 |

本机验证从 WSGI 接口发起任务，使用源码编译的 CLI 下载测试 HLS，通过 FFprobe 核验音视频轨，再用小程序的实际网络客户端读回 JPEG 与 MP4。Node 测试替代了微信登录和相册原生接口。WXML 和 WXSS 另经微信编译器验证。真机、正式微信登录及生产网络仍需在实际 AppID、域名和服务器就绪后验收。

```sh
PYTHONPATH=api CAPTAE_TEST_HTTP=1 python -m unittest discover -s api/tests
node --test miniapp/tests/client.test.js
```

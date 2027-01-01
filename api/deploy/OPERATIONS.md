# techsync.cn 部署记录

2027-01-02，AWS 和阿里云依次将 Captae CLI 从 1.0.0 升至 1.2.0，保留 Python 服务、网页和资源限制。详见[上游功能差异、双机验证和回滚方法](UPSTREAM-1.2.0.md)。

2027-01-01 至 02，阿里云国内下载进程更新至 `d635523`，按内存余量调度本地媒体命令。资源限制、线上样本和回滚方法见[内存保护记录](MEMORY.md)。

2026-12-31，阿里云网关、国内下载进程和网页更新至 `611c739`，支持网页版直播吧公开短视频。隔离测试期间的内存故障、修复、上线验证与回滚路径见[直播吧记录](ZHIBO8.md)。

2026-12-28，双机 Python 服务启用独立解析和下载调度。阿里云增加回环实时进度服务，网页已同步更新。运行参数、验证结果和本次回滚路径见[调度与实时进度](PROGRESS.md)。

2026-12-28，AWS 和阿里云已先后升级到 Captae CLI 1.0.0。两台机器沿用原发布目录，版本以实际执行的 CLI 为准。详见[上游改动、双机验证和回滚方法](UPSTREAM-1.0.0.md)。

## 正式域名入口

2026-12-19 维护者确认备案接入通过。[techsync.cn](https://techsync.cn/) 首页跳到 [下载页](https://techsync.cn/captae/)，网页使用同源的 `/captae/api/`。[管理控制台](https://techsync.cn/captae/admin/) 仍需管理员登录。原 IP 首页继续跳到原应用登录页。IP 和域名的浏览器会话各自独立。

小程序的 `miniapp/config.js` 只配置 `https://techsync.cn`，客户端拼接 `/v1/`。维护者已确认微信后台的 request 和 downloadFile 合法域名都已配置。开发者工具保留域名、TLS 和证书校验，重新编译后验证微信自动登录和相册保存。

IP 和域名共用 `captae-aliyun-routes.conf`。仅在域名的 HTTPS 站点精确匹配首页，避免影响 IP 和其他路径。原 IP 证书仍为自签名。两种入口向 AWS 回源均校验证书。切换、测试与回滚详见[域名切换记录](#域名切换记录)。

## 请求链路

```text
微信小程序 /v1/ ────────┐
网页 /captae/api/ ─────┴→ 阿里云 101.132.60.65 → 127.0.0.1:8787 API
                            ├─ B 站、小红书、抖音、微博图片 → 本机 worker → 预览与文件
                            ├─ 直播吧移动站公开短视频（仅网页） → 本机 worker → 预览与文件
                            └─ X、Instagram、Threads、TikTok → relay
                                 → HTTPS AWS 3.0.41.193 → API / worker
```

Nginx 将小程序和网页请求交给阿里云本机 API。`source_url` 先验证并规范化分享链接，`relay.backend_for_url` 再按主机名决定执行位置。B 站、小红书和抖音的短链均在阿里云展开。任务 ID、查询、选择与文件接口对客户端保持不变。阿里云统一保存任务索引及微信会话，海外任务的 AWS ID 只存在服务器数据库中。

国内图片、视频在阿里云下载及存储。海外文件仍在 AWS，阿里云按用户归属验证后流式返回，不额外保存一份。Nginx 不启用代理缓存或磁盘缓冲。入口请求体限制为 16 KiB，读取超时为 180 秒。登录限流每 IP 每分钟 10 次、突发 8 次，不限制正常任务轮询。新版客户端优先接收 WebSocket 进度，状态或文件数量变化时再读取 HTTP 任务列表，断线自动恢复轮询。

AWS 已有 `2ammoss.com` 证书，SAN 同时包含 `www.2ammoss.com`。新增独立 HTTPS 站点使用后者，阿里云连接固定 IP `3.0.41.193`，发送 `www.2ammoss.com` 的 SNI/Host 并校验证书链和主机名。这个回源域名不需要配置到小程序，也不依赖阿里云对它进行 DNS 解析。原有 `2ammoss.com` 及 IP 站点保留。

登录限流由阿里云执行。AWS 原 Nginx 的来源信任规则保留。relay 使用共享密钥签发 60 秒 HMAC 委托令牌，只有显式配置 `CAPTAE_TRUST_RELAY=1` 的 API 才接受。自 `be571d9` 起，新海外任务的委托身份为独立随机编号。阿里云校验真实归属、限额与付费状态，AWS 按任务编号隔离。客户端登录凭据、微信 OpenID 和网页身份均不随新任务转发。升级前已存在的任务保留旧绑定，直到过期。

### 2026-12-26 抖音首帧与手机网页视频保存

北京时间 23:54:35 在阿里云 `/opt/captae/releases/miniapp-7d83fe7` 发布 `e2c04e6`。更新 `api/douyin.py`、`api/previews.py`、`api/browser.py`、两份对应的下载测试及 `web/dist/app.js`。未覆盖该主机上与开发分支有差异的浏览器测试。无数据库迁移，未更改 Nginx、AWS、小程序包和云资源配置。

切换前校验文件摘要、当前版本、国内队列和 API 连接。备份后停止空闲的国内下载进程，原子替换服务端文件。通过 Gunicorn 的 HUP 平滑加载新版 API，确认下载首页的媒体策略后再替换网页脚本，最后启动国内下载进程。切换时 4 次 HTTPS 首页抽查均正常，API 主进程、转发进程、Nginx 进程以及 32 份 Nginx 配置摘要均未变化。相关数据见[抖音和网页复测](../DOUYIN-LOG.md)。

如需回退本次优化，先确认尚未发布后续修改。下列脚本会检查运行目录、文件版本和队列，先回退网页脚本，再恢复原有 API 与下载进程。新旧文件和校验清单位于同一备份目录。回退更早的版本前应先完成这一步。

```sh
python3 /opt/captae/rollback/video-transfer-e2c04e6/release.py rollback
```

### 2026-12-26 抖音清晰度和网页

阿里云在 `/opt/captae/releases/miniapp-7d83fe7` 内分两次更新。先部署 `1c72a1d` 的抖音解析、共用视频选档和网页，再部署 `a9aa492` 的播放节点跳转兼容。两次均在本地队列空闲时只重启 `captae-worker`。API、relay、Nginx、AWS 和小程序包未更换。阿里云的 `worker.py` 和 `media.py` 保留原有平台差异，校验时以两次备份内的 `checks.json` 为准。详见[实测记录](../DOUYIN-LOG.md)。

如需撤回，先确认当前仍是该版本，等待国内任务结束。仅撤回备用节点修复时执行第一行。若需完整回退，等依赖新画质的任务完成或到期后，再执行第二行。各脚本核验文件摘要与队列状态，保留现有数据库。如后续已更新文件，按最新发布记录处理。

```sh
python3 /opt/captae/rollback/douyin-edge-a9aa492/release.py rollback
python3 /opt/captae/rollback/douyin-quality-1c72a1d/release.py rollback
```

### 2026-12-19 小程序免费首发准备

阿里云由 `weibo-06a5950` 升至 `miniapp-be571d9`，再切换至 `miniapp-7d83fe7`。前者增加兼容的 `jobs.relay_owner` 列和海外确认，后者只同步控制台提示、翻译、测试及构建产物。每次均在任务队列空闲时切换，保留前一版本路径于 `/opt/captae/rollback/<版本>/previous-release`。核对 135 个文件、三个 Captae 进程及 28 个 Nginx 配置文件的摘要。未变更 Nginx、AWS 或收费状态。客户端至少使用 `2532815`。详见 [验收记录](../MINIAPP-RELEASE-LOG.md)。

回退控制台可以切回 `miniapp-be571d9`。若必须退到更早的 API，先停止新任务进入并确认使用新委托编号的任务已经过期，旧代码无法读取该编号。保留新增列，不回滚数据库。旧 API 缺少境外确认保护，恢复对外服务前要核实处理范围与客户端版本。

## 配置文件与变更范围

| 主机 | 仓库文件 | 新增的服务器路径 |
| --- | --- | --- |
| 阿里云 | `aliyun-techsync.nginx.conf` | `/etc/nginx/sites-available/captae-techsync` 及同名 sites-enabled 链接 |
| 阿里云 | `aliyun-ip.nginx.conf` | `/etc/nginx/sites-available/captae-ip` 及同名 sites-enabled 链接 |
| 阿里云 | `aliyun-routes.nginx.conf` | `/etc/nginx/snippets/captae-aliyun-routes.conf` |
| 阿里云 | `aliyun-limits.nginx.conf` | `/etc/nginx/conf.d/captae-limits.conf` |
| 阿里云 | `aliyun-api.service` | `/etc/systemd/system/captae-api.service` |
| 阿里云 | `aliyun-worker.service` | `/etc/systemd/system/captae-worker.service` |
| 阿里云 | `aliyun-relay.service` | `/etc/systemd/system/captae-relay.service` |
| 阿里云 | `aliyun-swap.swap` | `/etc/systemd/system/opt-captae-swapfile.swap` |
| 阿里云 | `renew-techsync.sh` | `/etc/letsencrypt/renewal-hooks/deploy/captae-techsync`，权限 755 |
| AWS | `aws-techsync.nginx.conf` | `/etc/nginx/sites-available/captae-techsync` 及同名 sites-enabled 链接 |

这些配置只针对当前两台已部署机器。阿里云原有 `nginx.conf`、`sites-available/webapp`、`snippets/secretchat-http.conf`、`snippets/secretchat-https.conf`、已有证书和应用均保持不变。新增站点继续引用原有 secretchat HTTPS 路由。除域名首页、`/v1/` 和 `/captae/` 外，原应用请求仍转交原本的 8899 服务。域名的 HTTP 入口跳转到 HTTPS，ACME 验证目录除外。

AWS 新站点复用已有 `captae_login` 限流区、`captae-upstream.conf` 和 `captae-jobs.conf`。分流部署通过新增 `captae-api.service.d/routing.conf` 和 `captae-worker.service.d/routing.conf` 切换代码路径及委托配置，原 unit 文件、旧站点、SSH/防火墙规则保持不变。小程序本次不需要改代码；`project.config.json` 中使用者本地的 AppID 及开发者工具配置保留，不纳入此次提交。

部署时先启动 API，再安装限流文件、公共路由片段及引用它的站点。更新本次新增的站点文件后，先执行 `nginx -t`，通过后执行 `systemctl reload nginx`。需要撤销整个 Captae 入口时，仅移除对应机器 `/etc/nginx/sites-enabled/captae-techsync` 链接，阿里云另移除 `sites-enabled/captae-ip` 链接，再检查并 reload；原有站点会继续工作。

## 双机服务与维护

在各主机执行 `readlink -f /opt/captae/current` 查看当前版本，网页静态文件在版本的 `web/` 目录。此前版本保留供回滚。独立账号 `captae` 使用 `/var/lib/captae` 保存 SQLite 与临时文件，目录权限 `0700`。CLI 在 `/opt/captae/bin/captae`，Python 工具在 `/opt/captae/venv`，不会写入原 Java/MySQL 应用目录。

| 配置 | 阿里云 | AWS |
| --- | --- | --- |
| `/etc/captae/wechat.env` | `WECHAT_APP_ID`、`WECHAT_APP_SECRET`，供 API 使用 | 保留既有凭据，兼容原入口 |
| `/etc/captae/relay.env` | `CAPTAE_AWS_ORIGIN=https://www.2ammoss.com`、`CAPTAE_AWS_ADDRESS=3.0.41.193`、`CAPTAE_RELAY_SECRET` | 相同 `CAPTAE_RELAY_SECRET`、`CAPTAE_TRUST_RELAY=1`；不设 AWS_ORIGIN |
| 运行进程 | `captae-api`、`captae-worker`、`captae-relay` | `captae-api`、`captae-worker` |

两份 env 文件均为 `0600 root:root`，只由 systemd 注入需要它们的服务。阿里云下载 worker 不接收微信或委托密钥。轮换微信密钥时更新两台 `wechat.env` 并重启各自 API；轮换共享委托密钥时同时更新两台 `relay.env`，重启 AWS API、阿里云 API 和 relay。不要把 env 文件、完整进程环境或令牌输出到日志。

阿里云使用与 AWS 相同的 Captae CLI 0.5.0、yt-dlp 2026.11.23、gallery-dl 1.32.21、gunicorn 27.0.1，系统 FFmpeg 6.1.1、aria2 1.37.0。CLI 直接使用上游二进制，升级和回滚见[双机升级记录](#2026-12-20-双机-cli-升级与小红书失败提示)。阿里云 apt 安装缺少的媒体工具及其依赖，未升级既有软件包。Python 包安装到独立 venv。

阿里云内存约 1.7 GiB，已有 Java/MySQL 应用。API 内存上限 192 MiB，国内 worker 软阈值 216 MiB、硬上限 256 MiB、CPU 上限单核的 80%，relay 上限 96 MiB。主机沿用独立 `/opt/captae/swapfile` 2 GiB，国内 worker 禁用交换。worker 启动媒体命令前按[内存保护规则](MEMORY.md)检查余量，磁盘仍需至少 570 MiB 工作空间加 512 MiB 余量。资源不足时可能返回 `busy`。

数据库启动时事务性补齐 `backend`、`remote_id` 两列，旧任务默认 `local`；AWS 因而仍由原 worker 执行。阿里云切换前已复制 AWS 的 4 个有效会话，切换时没有存续任务。以后迁移旧 AWS 任务时须设 `backend=aws`、`remote_id=旧 ID`，保留原 ID/用户归属；**不要再次导入 `request` 以 `relay-` 开头的新委托任务**，它们已经有阿里云索引。复制 SQLite 时使用 backup API 或事务导出，不直接复制正在使用的数据库文件。

更新服务前先确认没有 `probing` / `downloading` 的任务，再切版本、重启对应服务。阿里云本地与 relay 分别使用 `worker.lock`、`relay.lock`，恢复逻辑只处理各自的队列。当前同类 worker 仍只允许运行一个。

```sh
systemctl is-active captae-api captae-worker captae-relay
systemctl show captae-api captae-worker captae-relay -p Id -p MemoryCurrent -p NRestarts
nginx -t
```

若只回滚分流：把阿里云 `/opt/captae/rollback/aliyun-routes-before-routing.conf` 恢复到 Captae 专用路由片段，`nginx -t` 后 reload，恢复全部请求转 AWS。保留阿里云数据库和任务文件，不删除原应用配置。阿里云新发会话会在 AWS 收到 401 后由客户端重新换取；阿里云本地任务在旧链路不可见，应先停止接单、等任务完成并告知影响。AWS 委托能力可保留，随后在无任务时停用阿里云 Captae 服务。完整代码回滚可移除 AWS 新增的两个 `routing.conf` drop-in 并重启其 API/worker；旧数据库新增列兼容旧代码。

## 证书与续期

- 阿里云：`/etc/letsencrypt/live/captae-techsync/`，域名 `techsync.cn`，当前证书有效至 2027-03-02。使用既有系统 `certbot.timer`；新增的 deploy hook 只在本证书续期成功后校验并 reload Nginx。
- AWS：复用 `/etc/letsencrypt/live/2ammoss.com/`，当前证书有效至 2027-03-02。使用既有 `captae-cert-renew.timer`，保持原有域名的 DNS 和 HTTP ACME 路由可达。此次未更改该证书或它的续期配置。
- TLS 私钥仅在各自服务器中，未复制到另一台机器或仓库。AppSecret 仅存放在两台服务器的 `/etc/captae/wechat.env`，不进入客户端或仓库。

2026-12-19 阿里云的 `certbot renew --cert-name captae-techsync --dry-run` 模拟续期成功，`certbot.timer` 已启用并运行。保留公网 80 端口的 `/.well-known/acme-challenge/` 路径。

## 2026-12-02 变更与验收记录

1. 核对 DNS、两台主机站点和服务状态，记录阿里云原配置校验值及 HTTP/HTTPS 响应，避免覆盖现有服务。
2. 为阿里云新增独立站点，签发 `techsync.cn` 证书。检测到阿里云公网 HTTP 返回 `403 / Non-compliance ICP Filing`；从 Mac、AWS 测试公网 HTTPS，连接被重置。服务器本机访问正常。已经要求维护者核实备案接入；当前不能宣称小程序公网链路可用。
3. AWS 单独为 `techsync.cn` 申请证书时也被该公网拦截阻止，未签发、未安装相关证书。最终使用 AWS 已有的 `www.2ammoss.com` SAN，在新站点完成经过证书校验的 HTTPS 回源，不依赖被阻断的跨服务器 ACME 转发。
4. 两台 Nginx 的配置检查均通过，平滑加载完成；阿里云访问 AWS 回源站点、阿里云本机访问 `https://techsync.cn/v1/jobs` 都返回 API 的 `401` 且证书校验通过。两个续期 timer 均保持启用。
5. 阿里云原有 4 份配置的 SHA-256 与变更前一致，原 `1ammoss.com` 的 HTTP、HTTPS 请求仍返回相同的 302 登录跳转。客户端现有 3 项测试、JS 语法和 i18n 检查通过。
6. 从阿里云本机连接 `techsync.cn` 的 HTTPS 站点，完整经过 Nginx → AWS → API/worker，提交 Threads 与 Instagram 任务、轮询并选择下载，分别取回 1,833,100 字节 JPEG 和 1,949,831 字节 MP4。验证了 TLS 域名/证书链、401 鉴权、413 请求体限制、文件类型、长度及禁止缓存；测试会话和任务已清理。本项仅验证服务器内部完整链路，不包含仍被阻断的公网入口，也不包含真实微信登录。
7. 根据维护者暂用 IP 的要求，新增独立 `captae-ip` 站点并复用公共路由。原配置和原 IP 证书 SHA-256 均保持不变，原域名首页与 IP 首页仍返回原本的 302。公网 IP 的 `/v1/jobs` 正确返回 API 的 401。本次准备、最终未采用的独立 IP 证书工具目录已清理。
8. 本机通过公网 `https://101.132.60.65` 重跑完整任务流程，成功下载同一 Threads JPEG 与 Instagram MP4，字节数及 SHA-256 均与第 6 项相同。测试固定核对原 IP 证书指纹，且通过未登录 401、超限请求 413、禁止缓存等检查；临时测试数据与会话已清理。小程序客户端 3 项测试及 JS 语法检查再次通过。真实微信登录和真机相册保存不在此次验收范围。
9. 将维护者提供的 AppID/AppSecret 写入 AWS `/etc/captae/wechat.env`，保留文件中的其他配置，权限为 `0600 root:root`，并重启 `captae-api`。从 AWS 调用微信官方稳定版接口凭据接口（普通模式、`force_refresh: false`）验证成功；未输出或保存返回令牌。阿里云公网入口仍正常返回未登录 401。密钥没有写入客户端、仓库或文档，真实 `wx.login` code 的登录流程仍需在开发者工具或真机中验证。
10. 按维护者要求增加域名分流。先编写失败测试，再实现共享任务索引、独立本地/海外队列、短时委托鉴权及海外文件流；API 只增加内部字段，客户端协议与 Rust 下载逻辑保持不变。补充低磁盘余量保护，避免挤占原应用磁盘。
11. 核对阿里云原应用、配置与资源后，新增独立账号、目录、venv、媒体工具、三个 systemd 服务及 swap unit。AWS 先升级兼容 API，再迁移有效会话、启动阿里云服务，最后仅切换 Captae 路由片段。原应用配置和证书的五项 SHA-256 均与下列基线一致，原首页响应保持正常，新增服务无异常重启。
12. macOS、Aliyun Linux、AWS Linux 回归各运行 23 项 Python 测试，其中 22 项通过、1 项真实 CLI 本地测试因未启用对应开关而跳过；新增实际 HTTP 双服务测试已运行。小程序 Node 客户端 3 项测试通过。HTTP 集成测试使用固定测试媒体；真实平台另见下一项。
13. 公网 IP 入口同时提交 B 站、小红书、Threads、Instagram 任务，核对数据库证实只有后两项进入 AWS。Threads JPEG 为 1,833,100 字节，SHA-256 `12652d5c2ff9576a23fbeedce1806b011900e37ee77ab6be142c253f90d6b4d8`；Instagram MP4 为 1,949,831 字节，SHA-256 `9d6216a2a14bd739eae6d5246f6e10b5b33cd0b9304c3242f50fb63aaf0a4e0c`。文件长度及 FFprobe 核验通过，未登录返回 401，另一用户读取返回 404。测试会话、任务与媒体已清理。
14. 国内来源仍有未解决限制：B 站 `BV17x411w7KC` 在阿里云 CLI 返回 `unsupported`，单独 yt-dlp 诊断显示源站 HTTP 412；小红书 `xhslink.cn/o/6viyRBxisPX` 在阿里云返回 `need_login`。分流已生效，不等于这两项真实下载验收通过。未加入来源平台账号或修改原下载引擎。
15. 整理分流操作、迁移、回滚与验收记录，同步更新上线清单。未扩展原应用权限、修改 SSH 管理规则或调整小程序接口。ub-mode 指定的 crapper/dryer/mutator 工具在本会话不可用，验证采用行为测试、实际 HTTP 与部署后的真实媒体请求。

原配置校验值（用于核对本次变更边界）：

```text
48c6a4ec1e1fd28ccf968490f07e34a1d7f755793b2108a3ed8670b1ee2a0aa2  /etc/nginx/nginx.conf
1ec7b677c94d4c62dded5c0539f5c71759dd24f46e27553b8c7009b52f3149e0  /etc/nginx/sites-available/webapp
2816276bcf803e7b5d31c46865f543d39e39fe507de4caa61043d62e067a9425  /etc/nginx/snippets/secretchat-http.conf
d81c614a694c87dfbb9c81d3c1e5767cb54233d770d2302d5488c4680c6aa194  /etc/nginx/snippets/secretchat-https.conf
7edefad580f2a02d63ca7de1c27c07f08ad351f3aa232f5036c23e9031809fe2  /etc/nginx/ssl/ip.crt
```

## 2026-12-08 浏览器入口

维护者确认使用 `/captae/` 并保留原首页。当前可访问 **http://101.132.60.65/captae/**，无需微信身份或域名白名单，使用浏览器独立 cookie 会话。备案通过后的正式地址为 `https://techsync.cn/captae/`。HTTP IP 入口仅作当前功能验证，不作为小程序合法域名或正式 HTTPS 替代。

变更范围与执行记录：

1. 先建立浏览器身份、文件归属、ZIP、同源保护和 GIF 字节保留的失败测试，再实现 `api/browser.py` 包装原 API。新增 `web/` 原生 HTML/CSS/JS；未添加运行依赖，未修改 Rust 核心或 CLI。
2. 增加浏览器会话与静态文件固定白名单、文件附件响应和流式 ZIP；原 `/v1/` 仍需原会话鉴权。随机浏览器用户与微信 OpenID 分开，浏览器 cookie 不会替换微信身份。来源错误优先保留已有的具体错误，避免被 CLI 的通用 `unknown` 覆盖。
3. 在阿里云 Captae API unit 增加 `CAPTAE_WEB_HOSTS`；AWS 保持不开启网页入口。新增 `/etc/nginx/snippets/captae-browser.conf`（仓库 `aliyun-browser.nginx.conf`），只被 Captae 专用站点引用。在已有 `captae-ip` 文件内新增具名 HTTP 80 server，`/captae/` 指向本机 API，首页、secretchat 与 ACME 沿用原路由。Captae 限流 map 增加浏览器 session 路径，不限制正常轮询。
4. 备份原 Captae 配置到 `/opt/captae/rollback/web-20261208/`，先上传独立新版本并在两台 Ubuntu 上通过回归，再确认无运行任务、切换 `current`、重启 Captae 服务。`nginx -t` 通过后平滑 reload。AWS 的 Captae drop-in 改为引用 `current/api`，没有改原 unit 文件。
5. 上述五份原应用配置/证书的 SHA-256 与原基线完全相同。公网 IP 原首页仍返回 302，网页路径返回 200。阿里云 API、worker、relay 均 active，无异常重启；实测空闲占用约 30 / 30 / 14 MiB。
6. 两端 Python 测试 28 项：27 项通过，原需真实 CLI 的本机测试开关未开启而跳过 1 项；双服务 HTTP 测试已运行。小程序与网页 Node 测试共 10 项通过。JS 语法、i18n、TypeScript 和演示构建通过。独立 Chrome 验证完整文件流程、ZIP 解包、390 像素视口、刷新后恢复、旧轮询不覆盖新任务及断网提示；没有使用用户浏览器里的平台登录状态。
7. 本机最终 Python 回归同样 27 项通过、1 项跳过。验收后按记录的 ID 清理阿里云 9 项测试任务及 AWS 对应 4 项任务、媒体与任务用户会话；其他任务未改动。两端专用版本目录同步最终源码。原有 `miniapp/project.config.json` 本机修改保留，不纳入此次提交。

公网样例结果（真实 API / worker / 下载工具，不能等同平台全部支持）：

| 样例 | 结果 |
| --- | --- |
| B 站 `opus/376877663625978390`，选择单图 | 阿里云下载 JPEG，131,028 字节，618 × 618 |
| B 站 `opus/1033007447949705239`，选择第一项 | 阿里云下载 GIF，3,996,983 字节，640 × 1024，31 帧，SHA-256 `9672ff3e3c90e6ac7245a9668b9763acb7c3d459e8d1e2bf96c9ea54b64bb502` |
| Threads `share/BBpup13JAV`，全部素材 | AWS 下载 18 张图，阿里云流式 ZIP 35,449,437 字节；ZIP 完整性与条目数量检查通过 |
| Instagram `reel/Chunk8-jurw` | AWS 下载 MP4，1,949,831 字节，H.264、720 × 1280 |
| B 站 `video/BV17x411w7KC` | 仍返回 `unsupported`，视频解析尚未验收 |
| 小红书 `xhslink.cn/o/6viyRBxisPX` | 仍返回 `need_login` |
| X `giphz/status/657991469417025536/photo/1`、`starwars/status/665052190608723968` | 旧样例分别失败为 `unknown`、`network`；后续需有效样例或明确来源访问条件 |

浏览器入口文件返回已验证另一用户 404、无会话 401。独立 Chrome 通过公网 IP 完成 B 站 GIF 的输入、读取、单项选择、准备、点击下载，获得同一 3,996,983 字节文件，页面无 JavaScript 错误。来源 GIF 保留原字节，测试生成的 GIF/MP4 也检查了帧数及 H.264/AAC 音视频轨。GIF 在微信真机相册中的行为不在此次浏览器验收范围。

回滚网页：恢复备份中的 Captae IP 站点、路由片段、限流 map 和 API unit，移除新增 `captae-browser.conf`；校验 Nginx 后 reload。需要连代码一起回滚时，使用备份 `previous-release` 恢复 `current`，并恢复 AWS 的原两个 Captae drop-in，daemon-reload 后在任务结束时重启 Captae 服务。不要删除数据库、原站点或用户任务文件；原应用配置不参与回滚。

## 2026-12-08 B 站、小红书、X 排查与修复

这是上节网页初次验收后的后续结果，替代其中 B 站视频/小红书未通过的状态。

1. 在独立临时目录对同一链接运行原 Captae CLI、yt-dlp 和 gallery-dl，保留原生产数据及账号配置。B 站失败发生在桌面页面 HTTP 412；隔离试验 [yt-dlp 2026.12.06](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.12.06) 及其浏览器兼容请求同样失败，因此没有更新生产依赖。
2. 小红书原始完整分享参数与规范化后的参数都在桌面页面跳到登录页，移动页面则直接返回公开笔记。先增加失败测试，再让 `media.py` 使用移动 User-Agent 并兼容 `noteData.data.noteData`，核对笔记 ID，继续复用原 `rednote_media` 和图集下载流程；旧桌面结构仍支持。用户新提供的视频也已验收，没有导入任何平台 cookies。
3. B 站移动页公开元数据与播放接口可用。新增 `bilibili.py` 仅在原 CLI 出现可恢复的解析错误后介入；保留视频 ID、分 P、会员/试看检查，只选择实际返回的清晰度与白名单内的 CDN。旧单文件链接曾跳到未获信任的 CDN 域名，没有扩大白名单；采用平台返回的 DASH 音视频轨，复用下载限制、FFmpeg 合并及 H.264/AAC 兼容处理。
4. 从原图集下载循环抽出 `fetch_media` 供 B 站音视频轨复用；合计 190 MiB 上限、超时和重定向白名单保持生效。B 站 CDN 请求增加完整 Range 请求头。多分 P 自动选择当前段的最佳公开流，显式 `?p=` 链接才显示当前段清晰度，避免不同分 P 的画质选项混用。回归公开动态时另发现 `major.draw=null` 会触发旧解析器异常，增加失败测试后修复空字段兼容。
5. X 旧动画样例在 [yt-dlp 官方测试](https://github.com/yt-dlp/yt-dlp/blob/2026.11.23/yt_dlp/extractor/twitter.py) 已标记账号停用；旧 Star Wars 样例解析到的 `twitter:amplify` 地址返回 `500 Domain Not Found`。使用现有 gallery-dl/CLI 即通过下表有效样例，未替换 X 引擎或接入第三方解析服务。样例取自 [gallery-dl 测试](https://github.com/mikf/gallery-dl/blob/master/test/results/twitter.py) 和 yt-dlp 测试。
6. 本机、阿里云、AWS 最终各运行 37 项 Python 回归，36 项通过、1 项未开启的原 CLI 本机集成测试跳过；包括实际双服务 HTTP、真实 FFmpeg DASH 合并、GIF 字节保留、下载大小/超时、跨用户隔离等。10 项客户端/网页 Node 测试及 i18n、diff 检查通过。本次未修改 UI、Rust 或运行依赖。
7. 两端先部署到 `sources-20261208` 并跑测试，确认没有进行中任务后原子切换 `current`，只重启 Captae 自己的服务。未改 Nginx、证书、systemd 配置、环境密钥或原应用。回滚路径保存在 `/opt/captae/rollback/sources-20261208/previous-release`；恢复 `current` 到该路径、等待任务结束后重启 Captae 即可，不回滚数据库、不删除用户任务。
8. 独立 Chrome 在 390 像素视口通过公网输入 B 站 `?p=2`，选择 360p、准备文件并出现下载按钮，页面无 JavaScript 错误。按明确记录的 ID 清理阿里云 10 个验收任务和 AWS 对应 5 个任务、媒体及任务用户会话，保留其他用户任务；隔离试验的新版下载器包已移除，生产版本保持不变。
9. 最终使用正常引擎顺序复验原 B 站 GIF，SHA-256 与初次网页验收完全相同；直接调用动态备用接口不适用于该图文中的文章素材，仍由原 gallery-dl 负责。阿里云五份原配置/证书的 SHA-256 均与基线一致，Captae 服务正常，无异常重启。

公网文件验收（均经阿里云入口；X 由 AWS 处理）：

| 样例 | 实际文件 |
| --- | --- |
| B 站 `BV17x411w7KC` 第一段 | MP4 6,948,832 字节，512 × 288，199.333625 秒，H.264 + AAC；SHA-256 `1d6f0659e396b51fd07a7040ffd6088171d8e8c357cdfc8787862d4b2781c835` |
| B 站 `BV17x411w7KC?p=2`，选择 360p | MP4 10,920,652 字节，640 × 360，205.728367 秒，H.264 + AAC；SHA-256 `de1e094551c49ae5a00fbfa80f0fa39a7a5fb3f25a28fb59244e409c7af57754` |
| 小红书 `https://xhslink.cn/o/6viyRBxisPX` | 9 张 JPEG，整组 ZIP 5,801,337 字节；完整性及 9 个条目检查通过 |
| 小红书 `https://xhslink.com/o/Au1tvQAYH80` | MP4 15,022,576 字节，720 × 1280，210.218667 秒，H.264 + AAC；SHA-256 `bc6e19ed1ea10d193ef752cdd0e5e11da36c321f706444e60bbcd179f3c5fa87` |
| X `perrypumas/status/894001459754180609` | 4 张 JPEG，整组 ZIP 1,798,736 字节 |
| X `GrimboGrim/status/1839019491835129889` | 动画 MP4 97,602 字节，1280 × 578；平台以 MP4 提供动画 |
| X `carrotsprout_/status/1577924293023133696` | JPEG + MP4，整组 ZIP 810,430 字节；新版本部署后再次通过 |
| X `historyinmemes/status/1790637656616943991` | MP4 1,406,440 字节，728 × 720，H.264 + AAC |

这些结果证明上述公开样例通过，不代表会员、私密、已删除内容或所有清晰度均可获取。小程序真机保存、备案及正式 HTTPS 的待办仍见上线清单。

## 网页手机适配、素材预览与保存

当前代码版本 `2bee820`，两台服务器均使用 `/opt/captae/releases/web-mobile-20261210-v2`。沿用 `/captae/` 入口与既有平台分流，小程序接口保持兼容。

变更及复用范围：

1. `web/` 改为读取后展示缩略图选择，视频在点击下载时才选择画质；增加手机安全区、紧凑布局、触控按钮和保存弹层，未新增 UI 库或运行依赖。
2. `api/worker.py`、`media.py`、`bilibili.py` 传递解析器已有的私有预览信息；新增 `previews.py`，复用 FFmpeg 抽帧与原 CLI 的 `--sample`。图片与首帧仅生成临时 JPEG，不改变原素材下载格式。预览失败会回退封面或提示不可预览，不中止正式下载。
3. `server.py`、`relay.py`、`browser.py` 增加归属鉴权后的预览读取；新增 `files.py` 支持单段 Range，海外文件继续由 AWS 经阿里云流式回传。ZIP 内部请求去掉 Range，避免把部分文件放入压缩包。原 Rust、CLI 二进制、下载器版本、Nginx、systemd 配置、密钥和证书均未修改。
4. 手机可信 HTTPS 且支持文件分享时，准备当前单个文件后由用户再次点击调起系统菜单。HTTP IP 提供原图长按、原生视频打开及普通下载入口。网页不能强制保存到相册，分享完成只提示用户确认结果；PC 沿用浏览器默认下载位置。真实手机系统相册行为尚待用户在 iOS/安卓上确认。

验证和部署：

- 先编写预览、Range、移动保存行为的失败测试，再实现功能。本机与两台服务器各运行 43 项 Python 回归：42 项通过，1 项原有真实 CLI 测试因未开启开关而跳过。真实 CLI 另在 AWS 独立临时目录成功取到 Instagram 样片并抽出首帧。13 项 Node 测试、JS 语法、i18n、TypeScript、演示构建和完整 Chrome 浏览器回归均通过。
- 浏览器回归覆盖 320/375/390/430 像素视口、图片/GIF/视频缩略图、下载时选择画质、ZIP、手机保存弹层和 Range 视频 metadata。系统分享使用注入适配器验证调用时序及取消，不能替代真实 iOS/安卓相册验收；详见 `web/TESTING.md`。
- 新代码先上传独立版本目录，核对文件哈希、运行测试并确认无进行中任务，再切换 `current`。只重启 Captae 服务，两台服务均 active、`NRestarts=0`。阿里云原首页仍返回 302，`/captae/` 返回 200；原 IP 站点、secretchat 两个片段和 IP 证书/私钥共五项 SHA-256 与本次变更前一致。
- 通过公网入口提交真实链接，读取阶段小红书图文获得 9 张缩略图、Threads 获得 18 张；B 站 `BV17x411w7KC?p=2`、小红书 `Au1tvQAYH80`、X `historyinmemes/status/1790637656616943991`、Instagram `Chunk8-jurw` 均获得视频首帧。六类样例均在服务端完成正式下载，文件接口返回正确 MIME、总长度和 `206 bytes 0-1023`；Instagram 首帧补充部署后再次通过完整链路。此轮按已记录 ID 清理阿里云 7 个、AWS 4 个验收任务及对应文件、测试会话，保留其他用户数据。

回滚：`/opt/captae/rollback/web-mobile-20261210-v2/previous-release` 指向本次首轮版本，首轮的 `/opt/captae/rollback/web-mobile-20261210/previous-release` 指向此前 `sources-20261208`。需要撤销全部手机适配时，等待任务结束，将 `current` 恢复为后者，再重启两台 Captae 服务；不回滚数据库、不删除用户任务、不改 Nginx 或原应用。旧任务没有预览时需重新读取分享链接，才会生成新缩略图。

## 网页尺寸兼容与「多媒体助手」名称

1. 复现 768 像素窗口的素材区被侧栏挤压，改为 960 像素以内上下布局、宽屏居中限宽 1200 像素；保留手机双列缩略图和触控尺寸，增加桌面悬停反馈、单选组 Tab/方向键、画质焦点与 Esc 返回，弹层关闭按钮在滚动时保持可达。
2. 网页标签页与页眉、小程序默认导航和页面名称统一为「多媒体助手」，英文为 `Multimedia Assistant`。小程序移除重复的页面导航标题，运行时跟随界面语言；未改 AppID、开发工具配置、API 或下载逻辑。
3. 完整 Chrome 测试覆盖 320–1920 像素、手机横屏、鼠标/键盘与原保存流程，查看了桌面和手机截图。13 项 Node 测试、i18n、JS 语法、TypeScript、演示构建通过；额外核对小程序中英文导航标题和英文窄屏。未安装 WebKit 测试引擎，不宣称 Safari 真机验收。
4. 代码 `bd3e223` 上传到阿里云独立版本 `web-responsive-bd3e223`；激活前逐文件核对哈希、确认 API 源码与旧版一致且无进行中任务，仅重启 `captae-api`。公网页面及三份改动静态资源与本地哈希一致，标题与多尺寸布局验证通过；该公网 UI 验证拦截业务请求，未产生生产任务/会话。原站点与证书五项哈希不变，三个 Captae 服务均 active、无异常重启。AWS 无网页入口，此次未变更。
5. 回滚只需将阿里云 `current` 恢复到 `/opt/captae/rollback/web-responsive-bd3e223/previous-release` 记录的路径，再重启 `captae-api`；不调整 Nginx、环境或数据库。小程序改名在重新编译后生效，此次没有上传或发布新小程序版本。

## 无图片或视频时的处理

1. 先用失败测试复现：空解析结果自动补为单视频、音频/文档 URL 被当成图片、空文件列表仍标为 ready，以及旧空任务可继续排入下载队列。`worker.py` 改为要求视频证据或明确的图片/视频素材；`media.py` 按媒体扩展名（含 URL 的格式参数）区分图片和视频，其他文件不按图片处理；`server.py` 拒绝空/非图片视频选择。未修改 Rust、CLI 或外部下载器。
2. 网页和小程序都将空 select/ready 结果显示为 `no_media`，去掉虚构的视频卡片、素材选择与下载/保存按钮；小程序的准备/保存方法也拒绝非对应状态。统一提示「未发现可下载的图片、动图或视频，请尝试其他链接。」。正常视频缺少缩略图、GIF/静态图片以及混合素材不被误拒，网络/登录等具体错误仍保留。
3. 本机与两台服务器各运行 49 项 Python 回归，48 通过、1 项原真实 CLI 开关测试跳过；14 项 Node、完整 Chrome、i18n、JS 语法、TypeScript 与演示构建通过。新增网页测试直接断言空结果没有素材卡片、选择框或下载链接；小程序验证空状态不发起下载或保存。AWS 独立临时目录运行真实引擎确认 X `jack/status/20` 返回 `failed/no_media`，没有下载条目。
4. 候选版本先校验哈希并通过回归，确认没有进行中任务后先更新 AWS、再更新阿里云，只切换 Captae 版本并重启自身服务。两端 `REVISION` 为 `5bafb2235ee224b74f2cce27112d70353716ea33`，均 active、无异常重启；Nginx、systemd 配置、证书及凭据未改动。
5. 公网读取八条样例：纯文字 X 返回 `no_media` 且无条目/文件；B 站第二分 P、B 站 GIF 所在动态、小红书图文和视频、X 视频、Instagram Reel、Threads 图集均能正常选择素材并取得预览。此次实网验证针对读取阶段，未重复进行完整文件下载；正式下载流程由本地回归及此前实测覆盖。公网前端文件哈希与本次源码一致。按已记录 ID 清理阿里云 8 个、AWS 4 个测试任务及其文件、测试会话，其他用户数据保留。
6. 回滚路径在两端 `/opt/captae/rollback/no-media-5bafb22/previous-release`，分别记录各自上一版本。等待任务完成后恢复 `current` 并重启 Captae 服务即可，不回滚数据库或原站点。小程序代码已更新，需重新编译或发布新版本后生效。

## 2026-12-03 临时 IP 联调与后续安排（历史记录）

2026-12-03 iOS 联调排查：阿里云 API、worker、relay 均 active，没有服务崩溃日志。当前 IP 证书为自签名，标准 TLS 验证失败；Mac 与 AWS 绕过代理直连 `techsync.cn` 均被重置，HTTP 仍有备案拦截，尚不能切换为可用的手机入口。本次仅修改小程序：规范化微信 `errMsg`、明确连接错误、停止配置错误的自动重试、在手机上提前识别临时 IP 配置。开发者工具继续可用 IP；没有修改两台服务器或原应用配置。先编写 5 项失败回归再修复，最终 9 项客户端/页面测试、JS 语法、i18n、TypeScript 及演示构建均通过。手机完整流程仍等待域名接入与真机复测。

1. 核实 `techsync.cn` 的网站备案已接入阿里云，而不只是域名注册/实名认证或其他接入商的备案。阿里云给出了 [已备案仍被阻断的排查说明](https://help.aliyun.com/zh/icp-filing/basic-icp-service/support/web-site-suddenly-appeared-for-the-record-to-block-or-hang-and-so-on-and-so-forth)。阻断解除后重新验收公网 HTTPS 和证书自动续期。
2. 同一组 `WECHAT_APP_ID`、`WECHAT_APP_SECRET` 已配置到两台服务器，此前已在 AWS 通过官方接口校验。重新编译小程序，验证经阿里云的真实微信登录；后续如重置 AppSecret，按上文同时更新两台配置。未向公网启用模拟登录。
3. 微信公众平台中，将 `https://techsync.cn` 同时加入 request 与 downloadFile 合法域名。开发者工具重新编译，随后使用体验版测试真机登录、图片与视频保存。

## 收费控制台与 token（billing-9f3a7f7）

- 两端当前发布：`/opt/captae/releases/billing-9f3a7f7`，源码提交 `9f3a7f7`。61 个已跟踪发布文件逐个 SHA-256 校验后切换 `current`；服务 active，检查时 NRestarts=0。收费初始值并经管理接口复核为 `false`，金额 50 分，微信支付未配置。
- 阿里云新增独立 `/etc/captae/billing.env`（root:root 0600，只有管理员加盐密码哈希）和 `/etc/systemd/system/captae-api.service.d/billing.conf`（可选加载 billing/payment 环境文件）。用户名 `admin`，初始密码按维护者指定配置，未写入仓库或日志。没有创建商户密钥、没有模拟付款或实际扣款。
- 原 Captae 虚拟环境增加 cryptography 51.0.1 / cffi 2.1.1 / pycparser 3.12；阿里云没有 pip/ensurepip，使用 AWS 从 PyPI 下载的官方 wheel 离线安装到该虚拟环境，没有安装系统 Python 包。gallery-dl、yt-dlp、FFmpeg、Captae CLI 保持原版本。
- 新代码关闭 AWS 直接 `/v1/session`（实测 403），原 bearer 身份也被拒绝；阿里云委托访问正常。B 站/小红书继续阿里云本地，X/Instagram/Threads 继续 AWS。
- 本机和两端服务器各运行 80 项 Python 检查，79 通过、1 项原有真实 CLI opt-in 跳过；包括真实回环双服务收费路径。16 项 Node 检查、独立运行的收费与免费浏览器回归、i18n、TypeScript 和演示构建通过。微信真实支付未测试，商户待开通。
- 公网实测 8 个任务：B 站视频、小红书 9 图和台球视频、Threads 18 图、X 视频、Instagram Reel、B 站 GIF 都成功解析且预览可访问；X `jack/status/20` 返回 `no_media`。B 站 GIF 实际文件 3,996,983 字节，Threads 首图 1,833,100 字节，下载任务 ready 且 Range 0–1023 返回 206。使用的链接见此前样例清单。本次 8 个阿里任务和对应 4 个 AWS 委托任务及测试媒体精确清理，未触及其他用户任务。
- 管理台通过本机 SSH 隧道实测：初始账号登录、读到收费关闭/支付未配置、生成 1 个测试 token 并立即撤销、退出后 401。控制台留有该条标注 `Deployment verification (revoked)` 的审计记录，没有删除账本。公开 HTTP 管理接口返回 403 `https_required`，前端也在发密码前阻止公网 HTTP；网页仍 200，原 IP 首页仍 302。
- 已建立临时本机管理入口 `http://127.0.0.1:8792/captae/admin/`。隧道失效后按 `api/BILLING.md` 的 SSH 命令重建。域名 `https://techsync.cn/captae/` 当前公网 TLS 连接仍失败，不能把当前发布当作域名接入或微信支付上线完成。
- 对账 timer 模板已随代码提供，商户未开通时**尚未启用**。启用真实收款前必须配置商户/回调、启用对账、核实类目和 iOS 支付方式，并完成真机验收及退款流程。
- 两端 `/opt/captae/rollback/billing-9f3a7f7/previous-release` 保存上一发布目录；`jobs-before-billing.sqlite3` 是停服务后用 SQLite backup API 生成的 0600 一致性备份。表结构为增量新增，未删除原数据。当前收费从未开启，可以回退到 `no-media-5bafb22`；**开启收费后不可裸退旧鉴权代码或恢复旧账本覆盖新交易**，须保留收费校验并前向修复。
- 阿里云原 5 个文件哈希与部署前完全一致：default、secretchat-http.conf、secretchat-https.conf、ip.crt、ip.key。未修改 Nginx、原应用或证书。

## 缩略图多选与分批下载（batches-d3535a1）

- 两端发布目录 `/opt/captae/releases/batches-d3535a1`，源码 `d3535a1db8fa772d7153ff716ad96ed22a992e79`。66 个已跟踪文件逐个 SHA-256 校验；各自在隔离目录完成 87 项 Python 检查（86 通过，1 项原有 opt-in 跳过）。确认无活动任务后先切换 AWS，再切换阿里云。
- 仅切换 Captae 代码并重启自身 API/worker/relay。新增 jobs 的 `download_entries` / `download_errors` 字段；小程序旧 `entry` 参数保持兼容。现有引擎、依赖版本、凭据、计费开关和站点配置未修改。最终服务 active，NRestarts=0；公网前端五个改动资产与本机源码逐字节一致。原首页仍 302，原五个配置/证书哈希一致；AWS HTTPS 独立登录仍 403。
- 公网小红书 `https://xhslink.cn/o/6viyRBxisPX`（9 图，阿里云本地）和 Threads `https://www.threads.com/share/BBpup13JAV`（18 图，经 AWS）：两者先下 `[1,3]`，再下 `[2]`，最终文件顺序均为 `1.jpg, 3.jpg, 2.jpg`。第二批进行中第一张仍可 Range 下载，前后字节一致；原缩略图字节不变；重复提交已完成三项保持 ready 且不产生新文件。ZIP 完整性校验通过，包含上述三项。
- 实测保持生产收费关闭，未发起支付或消费 token。精确清理 3 个阿里云测试任务（包含一次测试脚本传错画质的解析任务）及对应 1 个 AWS 委托任务、文件与测试会话；未清理用户任务、账本或管理员审计。测试脚本已改用接口约定的空字符串表示自动清晰度。
- 启动后用接口、资源和 systemd 状态检查可用性；服务没有 `/health` 公共健康端点，其 401 不作为故障。两端 `/opt/captae/rollback/batches-d3535a1/previous-release` 指向 `billing-9f3a7f7`，停服务时用 SQLite backup API 生成 `jobs-before-batches.sqlite3`（0600）。需要回退时先等待任务完成，只恢复代码指向，不恢复旧数据库覆盖新交易；旧版不支持继续分批选择，但保留收费校验。

## Instagram 包装图集修复（instagram-baace5e）

- 两端发布目录 `/opt/captae/releases/instagram-baace5e`，源码 `baace5e1b042663e872ff4848573de92ae9293d1`。67 个发布文件校验 SHA-256；本机、AWS、阿里云各 90 项 API 回归（89 通过、1 项旧 opt-in 跳过）。确认无活动任务并备份 SQLite 后先切 AWS、再切阿里云，仅重启 Captae 自身服务。
- 根因：Instagram 帖子 `Dgf9e4AmHar` 是 10 张图的轮播。gallery-dl 游客请求跳转登录页，公开 embed 中的完整数据由 JavaScript 包装，旧 `json.loads(script)` 未提取 `contextJSON`，导致 `unsupported_media`。修复只在 `api/media.py` 增加纯 JSON 提取并复用原 `meta_post`；不执行脚本，不更改工具、账号配置、接口或计费。
- 服务均 active、NRestarts=0，AWS 活跃 `media.py` 哈希与本机源码一致。阿里云原五个配置/证书哈希不变。两端回滚目录 `/opt/captae/rollback/instagram-baace5e/` 保存 `previous-release`（`batches-d3535a1`）及 `jobs-before-instagram.sqlite3`（0600）；回退只切代码，不能以旧数据库覆盖新交易。
- 公网隔离 Chrome 提交用户原始带 `evlk` 链接，10 张缩略图有效，多选全部并完成 10 项下载。ZIP 内 `1.jpg` 至 `10.jpg` 全部为 JPEG，CRC 校验通过，解压文件合计 14,379,793 字节；完成时图片 DOM 不变且没有新增预览请求，浏览器无页面错误，收费保持关闭。
- 已精确清理本轮 2 个阿里云及对应 2 个 AWS 测试任务、媒体、测试会话和隔离候选代码，用户原失败任务及其他数据保留。旧失败任务不会自动重试，需重新提交链接。

## Instagram 分享短链（instagram-share-5a71453）

- 两端发布 `/opt/captae/releases/instagram-share-5a71453`，源码 `5a714536ca357bbc8b44e229533d341ef8978f74`。67 文件逐项 SHA-256 校验，本机及两端各 92 项 API 回归（91 通过、1 项旧 opt-in 跳过）。确认无活动任务、备份数据库后先 AWS 后阿里云切换，仅重启 Captae 自身服务。
- 根因是 `source_url` 删除 Instagram 短链的 www，站点 301 加回后又被删除，五次跳转耗尽。仅一行正式逻辑改动，使 Instagram 分享短链与 Threads 一样保留 www；增加跳转与三种短链路径回归。保持逐跳地址校验及既有解析/下载/计费流程。
- 原始链接映射：`share/BCRKn5JQBB` → `p/DgfZXNkk2hG`（5 图）；`share/BAYhzVMHOH` → `p/DghnW-fDZ2Z`（11 图、4 视频）。对照 `p/DftMZimlcza` 保持 4 图。`img_index` 仅为原站展示位置，本服务仍读取整帖；跟踪参数继续移除。
- 两端服务 active、NRestarts=0，AWS 活跃 worker 哈希与源码一致。阿里云原五个配置及证书哈希不变，没有修改账号、SSH 配置、引擎或依赖。回滚目录 `/opt/captae/rollback/instagram-share-5a71453/` 保存上一版本 `instagram-baace5e` 与停服务后的 `jobs-before-instagram-share.sqlite3`（0600）；回退仅切代码，不恢复旧账本覆盖新交易。
- 公网隔离 Chrome 完整读取两个原短链；第一条选第 1/5 项得到两张 JPEG（ZIP 内文件合计 2,232,397 字节），第二条选第 1/6 项得到 JPEG + MP4（合计 3,728,777 字节）。ZIP 的文件目录与 CRC 均通过，MP4 用 FFprobe 核实 H.264、6.533333 秒；用户直链对照仍返回 4 图，浏览器无页面错误，收费保持关闭。本次实测抽选下载，不宣称已下载混合帖全部 15 项。
- 已精确清理本轮 3 个阿里云和对应 3 个 AWS 测试任务、文件及测试会话，删除隔离候选代码，未改用户任务与账本。旧失败任务不自动重试，重新提交短链即可使用修复。

## 小红书原图（xhs-original-ade8ddb）

- 两端发布 `/opt/captae/releases/xhs-original-ade8ddb`，源码 `ade8ddb3b71860df3ecbc2a1483666a1f87a167e`，69 个文件逐项校验；本机及两端各 95 项后端回归（94 通过、1 项旧 opt-in 跳过）。先 AWS 后阿里云更新，切换前确认无活动任务并备份数据库，仅重启 Captae 服务。
- 原 H5 大图自带中央平台水印，现优先根据页面公布的 `fileId` 选择公开原图。只调整 `api/media.py` 的图片/封面地址选择，复用预览、下载、鉴权和收费流程，未改 Rust、CLI、依赖或前端接口。
- 已验证 9 张原图与视频原始封面地址可访问；公网网页显示 9 张预览、下载两张 PNG、手机尺寸保存弹层、Range、ZIP 均通过。首图交付字节与无中央水印的 1440×3168 原图完全一致。详细证据与限制见 `api/XHS-IMAGE-LOG.md`。
- 两端服务 active、NRestarts=0；收费保持关闭。Nginx、环境、证书与原站点未改，阿里云原五项配置/证书哈希不变。已精确清理一个本地测试任务及会话、远程隔离对比图片，没有产生 AWS 委托任务或改动用户任务。
- 两端 `/opt/captae/rollback/xhs-original-ade8ddb/previous-release` 均记录此前 `instagram-share-5a71453`；等待任务结束后只切回代码并重启自身服务，不用旧数据库覆盖新任务/交易。旧任务需重新读取分享链接才能使用原图。

## 读取链接保持页面位置（web-scroll-de374e4）

- 删除 `web/app.js` 提交成功后针对手机执行的 `result.scrollIntoView`。先复现滚动偏移，再验证首次/连续读取的 iPhone、Android 与电脑视口位置完全不变。完整浏览器流程、5 项网页 Node 测试、JS 语法、TypeScript 和演示构建通过；过程见 `web/TESTING.md`。
- 阿里云发布 `/opt/captae/releases/web-scroll-de374e4`，源码 `de374e41639ff3de21adce70ad16c62828deb6cc`。69 个发布文件核对哈希，逐个确认 API Python 文件与此前一致，确认无进行中任务后切换，仅重启 `captae-api`。AWS、worker、relay、环境、Nginx、证书及原站点未改。
- 公网 `app.js` 返回 200、`Cache-Control: no-cache`，SHA-256 `6ff2336c4dc181361faa1fbd5dcfff4e09f5ab5fe7908d75f5ac04896393b114` 与源码一致。真实公网静态页面上再次验证 3 种视口、首次及连续读取，输入卡片和滚动位置均稳定；此次浏览器检查拦截所有业务 API 请求，仅验证页面行为，没有创建生产任务或会话。阿里云三个服务 active、NRestarts=0，原五项配置/证书哈希不变。
- 本机 fixture 已正常停止并自动清理临时数据。回滚路径 `/opt/captae/rollback/web-scroll-de374e4/previous-release` 指向 `xhs-original-ade8ddb`；恢复链接后重启 `captae-api` 即可，不更改数据库。用户刷新网页即加载新行为。

## 图片批量保存（image-save-4be9943）

- 两端发布 `/opt/captae/releases/image-save-4be9943`，源码 `4be9943829c6ca47e30a4bc95d17ca865cd2d90d`。72 个文件逐项核对；本机与两端各 98 项 Python（97 通过、1 跳过），8 项网页 Node、原浏览器流程/分批选择/图片批量保存、i18n、语法、TypeScript、演示构建通过。先检查无活动任务，备份数据库后切换自身服务。
- 网页下载完成后按本次选择自动提供图片保存；视频交互不变。新增静态模块 `images.js`，原 ZIP 路由支持严格的 `images=条目编号` 过滤，仍执行所有者/收费/文件权限检查；没有改源站解析、Rust、CLI、worker 或小程序，也没有新增依赖。
- 公网原小红书 9 图链接选前两图，HTTP 下自动批量弹层、图片专用 ZIP、PNG 原图哈希和刷新不重复均通过；五个前端模块与本地字节相同，收费未开启。公网测试不代表系统相册验收；HTTPS 文件分享和手机系统确认限制详见 `web/IMAGE-SAVE-LOG.md`。
- 两端 active、NRestarts=0。阿里云原五项配置/证书哈希不变，未调整 Nginx、账号、环境或其他应用。已精确清理一个阿里云测试任务和对应文件/会话，没有 AWS 委托测试任务。
- 两端 `/opt/captae/rollback/image-save-4be9943/previous-release` 保存此前版本：阿里云 `web-scroll-de374e4`、AWS `xhs-original-ade8ddb`。回退仅恢复代码和重启 Captae，不恢复旧账本覆盖新交易。

## 图片独立文件批量下载（image-files-bc350ac）

- 阿里云发布 `/opt/captae/releases/image-files-bc350ac`，源码 `bc350acf616baadebb761a8cf991d17e11fda239`。72 个文件逐项校验哈希，逐个确认 API Python 与上一版完全相同；无进行中任务时切换，只重启 `captae-api`。AWS 保持 `image-save-4be9943`，下载分流和接口不变。
- HTTP 网页批量图片改为独立原文件下载，移除网页 ZIP 入口；HTTPS 系统分享保留，视频交互保留。浏览器可能要求多文件下载许可，可展开单张链接补下。没有修改数据库结构、Rust、CLI、小程序、依赖、收费配置或其他应用。
- Chrome 与 WebKit 实际下载 JPEG/GIF 并核对原始字节；完整浏览器流程与分批选择通过，8 项网页 Node、JS 语法、i18n、TypeScript、演示构建通过。独立测试服务已停止并清理临时数据。详见 `web/IMAGE-SAVE-LOG.md`。
- 阿里云三个 Captae 服务 active、NRestarts=0，原五项 Nginx/证书哈希不变。回滚路径 `/opt/captae/rollback/image-files-bc350ac/previous-release` 指向 `image-save-4be9943`；等待任务完成后恢复链接并重启 `captae-api`，不覆盖数据库。
- 公网 HTTP 实测既有小红书 9 图笔记的前两图，一次点击实际得到两个独立 PNG（5,976,114 / 5,312,562 字节），首图与已验证原图哈希一致。五个前端模块与源码相同，无 ZIP 入口，刷新不重复弹出，页面无脚本错误，收费未开启。已精确清理一个测试任务、文件与独立测试会话；没有 AWS 委托任务。

## iPhone 顺序下载（ios-download-cbc30a6）

- 用户真机一次批量操作只得到一张，确认先采用逐次点击下载下一张的方案。前端识别 iPhone/iPad（含桌面 UA），每次点击只发起一个文件，提供上一张重试和全部独立链接；不依赖同一点击自动触发多个下载。HTTPS 多文件系统分享、视频交互及 Android/电脑原行为保留。
- 阿里云发布 `/opt/captae/releases/ios-download-cbc30a6`，源码 `cbc30a6585afaff6b82139197c2c398e85013782`，73 个文件核对哈希，API Python 逐个确认与上一版本一致。无进行中任务后切换，仅重启 `captae-api`；AWS 保持 `image-save-4be9943`。三个 Captae 服务 active、NRestarts=0，原五项配置/证书哈希不变，没有修改 Nginx、账户、依赖或收费设置。
- Chrome/WebKit 顺序下载、原图/GIF 字节、单张重试、视频、HTTPS 分享及刷新通过；完整浏览器、分批选择、8 项 Node、JS 语法、i18n、TypeScript、演示构建通过。Playwright WebKit 不等同于 iPhone Safari 完整应用；真机系统确认待用户复验。
- 6 条 Instagram/X 用例逐条经公网解析，5 个公开帖子实际下载并解码通过，X 受限帖无媒体/文件；详细结果在 `api/tests/LIVE-SOURCES.md`。候选手机视口逐条验证保存界面；发布后正式资源与源码相同，三图顺序下载、重试、刷新再次通过。收费保持关闭。
- 精确清理 6 个阿里云及 6 个 AWS 测试任务、媒体与独立会话，保留用户任务。回滚目录 `/opt/captae/rollback/ios-download-cbc30a6/previous-release` 指向 `image-files-bc350ac`；等待任务完成后恢复链接并重启 API，不覆盖数据库。


## 2026-12-11：Liquid Glass 网页改版

发布代码 `9d2ff23`，阿里云 `/opt/captae/releases/glass-9d2ff23`。下载页和控制台改为 React 19 + 官方 Liquid Glass 组件；`web/dist/` 随提交部署，服务器不安装 Node。唯一 API 运行代码变化是 `browser.py` 的固定构建资源映射与组件所需样式 CSP；业务 API、下载引擎、收费、转发均复用原实现。

候选目录 Linux 98 项 Python 回归（97 通过，1 项既有可选真实 CLI 测试未开启），激活前验证 127 个文件哈希、其他 API 模块与旧版本完全相同、无进行中任务。保留旧发布回滚，只重启 API；API/worker/relay 均 active。公网下载页、管理页和 JS/CSS 均 200，字节哈希与提交构建一致；IP 原首页仍 302，原 5 项站点/片段/证书指纹未变化。

本机 Chrome/WebKit、控制台 token 流程和 6 条真实 IG/X 用例均已按预期复验（5 条正常解析与实际下载，X-02 受限且无下载控件）。线上 UI 再次验证原图独立保存与视频入口。之后核对归属并删除 Ali/AWS 各 6 个本轮测试任务及测试媒体，未改生产收费设置。详细组件来源、改动范围和验证边界见 [网页改版记录](../../web/LIQUID-GLASS-LOG.md)，构建流程见 [网页开发](../../web/DEVELOPMENT.md)。

## 2026-12-11：手机链接清空按钮

阿里云切换至 `/opt/captae/releases/clear-cb7fd0a`，分享输入框旁提供常驻「清空」文字按钮，48px 点击高度，清空后恢复输入焦点。仅网页源代码与构建调整，全部 API 模块逐字不变，AWS 程序不变；激活前核对 127 文件哈希与无进行中任务，只重启 `captae-api`，API/worker/relay 均 active。回滚记录 `/opt/captae/rollback/clear-cb7fd0a/previous-release` 指向 `glass-9d2ff23`。

Chrome/WebKit 手机和电脑尺寸、既有 glass 流程、构建/词表/源码哈希检查通过；6 条 IG/X 真链重新解析和抽样下载，5 条成功、X-02 保持受限无素材。候选网页保存及正式网页清空复验通过，公网页面/JS/CSS 与构建哈希相同。管理页 200、原首页 302，原 Nginx/证书的 5 项指纹与收费状态未变化。两端本轮各 6 个测试任务、媒体和会话已精确清理，详情见上述网页改版记录。

## 2026-12-11：TikTok 视频与图集

两端当前发布 `/opt/captae/releases/tiktok-cc633f7`（代码 `98b0a1d`、`cc633f7`），各 129 个文件逐项核验哈希。TikTok 的视频/图集和 vt/vm/www 短链交给原 AWS 分流，阿里云不向 TikTok 直接发起请求。API 只扩展来源/CDN、图集原帖匹配及 TikTok 高清视频的原格式下载/既有手机兼容转换调用；复用现有 CLI、yt-dlp、gallery-dl 和 FFmpeg。网页与小程序共用原接口，平台说明加入 TikTok，没有新增服务器依赖或修改 Rust/CLI。

本机、AWS、阿里云各 103 项 Python 检查（102 通过、1 既有可选测试跳过）；21 项客户端检查、构建、i18n 与浏览器回归通过。用户短链通过正式阿里云网页/API → AWS 得到 1080×1920 H.264/AAC MP4，另一个 5 图样例完成全部预览、首尾原图和正式网页顺序保存/重试。既有 6 条 IG/X 用例复验：5 条正常下载，受限 X-02 保持无素材/下载入口。小程序代码完成，按用户要求由其在 IDE 检查，未做真实登录或系统相册验收。详细结果见 [TikTok 记录](../TIKTOK-LOG.md)。

确认无活动任务后依次切换 AWS、阿里云，仅重启自身 API/worker/relay，最终全部 active。公网 HTML/JS/CSS 与构建一致，管理页 200；两端所有 Nginx 文件内容哈希前后一致，原站点、环境、证书与收费设置未改。已精确清理两端各 8 个测试任务、测试媒体和会话，以及未激活候选与临时上传包。

回滚记录 `/opt/captae/rollback/tiktok-cc633f7/previous-release` 分别指向阿里云 `clear-cb7fd0a`、AWS `image-save-4be9943`。等待任务完成后恢复代码链接并重启自身服务即可；无数据库结构改动，不恢复旧数据库覆盖新交易。

## 2026-12-19 微博原图

阿里云从 `douyin-source-ccb3d94` 切到 `weibo-06a5950`。在原版本上仅应用 `06a5950` 的 8 个 API、测试与网页文件变更，保留阿里云原有的其他平台实现。原目录 134 个文件、新目录 135 个文件均已逐一核验。先用独立数据目录验证公开微博图集和两种链接变体，再确认队列空闲，原子切换 `/opt/captae/current` 并重启 `captae-api`、`captae-worker` 和 `captae-relay`。三者工作目录均为新版 `api/`。28 份 Nginx 文件摘要未变。AWS 保持 `threads-inline-25bedc4`。见[验收记录](../WEIBO-LOG.md)。

回滚前确认没有待处理或正在执行的任务，等仍需下载的微博任务完成或过期。核对 `/opt/captae/rollback/weibo-06a5950/previous-release` 指向的上一版路径，原子切回该版本并重启上述三个服务。无需改动数据库、域名或 Nginx。

## 2026-12-19 Threads 公开嵌入页解析

AWS 新发布 `/opt/captae/releases/threads-122b116`，在 `tiktok-cc633f7` 基础上仅替换提交 `122b116` 的 `api/media.py` 与 `api/tests/test_media.py`。旧版和候选各核验 129 个文件。在队列空闲时切换 `current`，仅重启 `captae-worker`，核对进程工作目录、API 与 worker 状态以及 Nginx 文件哈希。阿里云保持 `controls-37f1ee9`，未修改服务和配置。验证见 [Threads 记录](../THREADS-LOG.md)。

回滚时等待 AWS 队列空闲，将 `current` 原子切换至 `/opt/captae/rollback/threads-122b116/previous-release` 记录的旧目录，再重启 AWS 的 `captae-worker`。无需恢复数据库。

## AWS Threads 正文引用图集

2026-12-19，AWS 发布 `threads-inline-25bedc4`。基于实际运行的 `threads-122b116` 只应用 `25bedc4` 中 `api/media.py`、`api/worker.py` 的改动和新增的 `api/tests/test_threads.py`，保留 AWS 原有平台配置。核对原版本 129 个文件、候选 130 个文件及空闲队列后切换 `/opt/captae/current`，仅重启 `captae-worker`。下载进程工作目录指向新版本，API 和 Nginx 进程保持不变，25 个 Nginx 文件校验值一致。阿里云未改动。验证结果见 [Threads 记录](../THREADS-LOG.md)。

需要回滚时等下载和排队任务结束，将 AWS 的 `/opt/captae/current` 原子切回 `/opt/captae/rollback/threads-inline-25bedc4/previous-release` 记录的 `/opt/captae/releases/threads-122b116`，仅重启 `captae-worker`，核对进程工作目录。无需恢复数据库或变更凭据。

## 阿里云抖音下载

阿里云发布 `/opt/captae/releases/douyin-2ce5ba7`。切换前对照 Git 核验旧版 129 个文件和新版 132 个文件。在队列空闲时切换 `current` 并重启本应用的 `captae-api`、`captae-worker`、`captae-relay`。三个进程的工作目录均指向新版。网页构建产物与公网返回逐字节一致，原首页仍返回 302，管理页返回 200。Nginx 配置目录的哈希未变。AWS 仍运行 `threads-122b116`。

两条抖音短链均在阿里云本机完成。核对两端任务、下载文件和发布前后回归的结果见[抖音记录](../DOUYIN-LOG.md)。

回滚前等待正在解析和下载的任务结束，确认没有排队任务。在阿里云将 `/opt/captae/current` 原子切回 `/opt/captae/rollback/douyin-2ce5ba7/previous-release` 记录的 `/opt/captae/releases/controls-37f1ee9`，重启上述三个服务并核对进程工作目录。旧版本不能处理抖音新任务。数据库结构未变，保留现有数据和收费配置。

## 抖音视频和图片选源更新

2026-12-19，阿里云从 `album-374842a` 切到 `douyin-source-ccb3d94`。前后各核验 134 个文件，只替换 `api/douyin.py` 和 `api/tests/test_douyin.py`。确认任务队列空闲后原子切换 `/opt/captae/current`，仅重启 `captae-worker` 并核对进程工作目录。API、relay 和 Nginx 进程未重启，28 个 Nginx 文件校验值不变。未修改 AWS。真实下载及限制见[抖音记录](../DOUYIN-LOG.md)。

如需回滚，等队列和执行中的任务清空，将 `/opt/captae/current` 原子切回 `/opt/captae/rollback/douyin-source-ccb3d94/previous-release` 记录的 `/opt/captae/releases/album-374842a`，只重启 `captae-worker`。已解析的任务保留原先选择的地址，新规则仅对重新读取的链接生效。

## 2026-12-20 双机 CLI 升级与小红书失败提示

先将 AWS 的 CLI 从 0.4.0 升到 0.5.0，从正式 HTTPS 网页完成第一轮回归后再升级阿里云。两机升级后使用相同链接、素材编号和画质重跑一轮。两台机器都保留原发布路径。使用上游 Linux amd64 包中经过校验的单个 CLI，SHA-256 为 `895d472d7535528550ad6bc1ca99fa66a7d71edf9014f3b3b53e6c98ad962ec6`。外部下载器、Nginx、路由、收费设置和数据库结构保持原样。

- AWS 只原子替换 CLI。阿里云在本机原有源码上应用 `16085b0` 的小红书增量，保留两机已有的 Threads 版本差异。替换 `api/worker.py`、`api/media.py`、`web/src/model.ts`、`web/en.js` 和 `web/dist/app.js`，网页脚本的 SHA-256 为 `6ab09fd6c3781d4ecfbcf7fd2fad97fce5089d4858154a3e89ca0f5709ee1bc5`。部署基线的 `REVISION` 未改，后续整包部署需包含此次增量。
- 两机各自保留旧 CLI、原程序、SQLite 在线快照和回滚脚本，备份仅 root 可读。切换前在副本演练更新和还原。需要撤销时，先核对本次备份清单和空闲队列，再按阿里云、AWS 的顺序执行各自备份目录中的 `rollback`，复查服务与正式入口。常规回滚只还原程序，不覆盖后续的用户任务或计费数据。
- 阿里云在写锁下确认本地任务没有排队或执行，再单独重启本地下载 worker。停妥后约 1.41 秒新进程取得工作锁。API、转发服务、Nginx 和 AWS worker 未重启。切换期间连续 32 次 HTTPS 下载页采样均为 200。北京时间 01:55:35 至 02:15:53，阿里云 1,059 条、AWS 298 条相关请求均无 5xx 或 499。阿里云部署前后各通过 48 项专项测试。用正式网页脚本和本地模拟响应核验了 6 类错误提示，失败时均无下载入口。

### 正式域名实链回归

[Instagram / X 清单](../tests/LIVE-SOURCES.md)中的 6 条在升级前经网页 API 逐条提交，并在两轮手机视口 Chrome 中重复提交。三次均由阿里云委托 AWS，版本顺序为两端 0.4.0、仅 AWS 0.5.0、两端 0.5.0。表中 10 个文件在三个阶段的 SHA-256 一致。

| 用例 | 链接与解析结果 | 每轮实际下载 | 网页与小程序页面回放 |
| --- | --- | --- | --- |
| IG-01 | 正常，10 图 | 第 1、10 图 | 网页首尾多选，小程序调用 2 次保存 |
| IG-02 | 短链正常，5 图 | 第 1、5 图 | 网页首尾多选，小程序调用 2 次保存 |
| IG-03 | 短链正常，11 图、4 视频 | 第 1、2 图和第 6 项视频 | 图片保存只含 2 张，视频单独处理 |
| IG-04 | 带索引链接正常，4 图 | 第 1、4 图 | 网页首尾多选，小程序调用 2 次保存 |
| X-01 | 正常，1 视频 | 720p，8,936,415 字节 | 画质选择及保存入口通过 |
| X-02 | 匿名访问受阻，`unavailable` | 0 文件 | 无素材及下载入口，未确认失效，保留用例 |

两轮各有 8 个委托任务和 6 个本地任务。Threads 18 图、TikTok 1 视频、小红书 9 图及 1 视频、B 站第 2 P、抖音 12 图和微博 15 图均能取回样本。抖音视频 `ZkUSG4aJ8Dw` 与 X-02 仍受阻。每轮 12/14 条成功，84 张图片和 8 个视频共 92 项预览。选中和取消没有重拉缩略图。每轮抽取 12 张图、5 个视频，共 57,113,374 字节，逐一解码和比对哈希，视频分段请求均返回 206。小红书首图的 PNG 结束块后有 286 字节，另验 732 个块的 CRC 和单帧解码通过。上次逐项区分 CLI 与备用下载路径的结果见[隔离验证](../XHS-PROBE-LOG.md)。

小程序以正式响应回放页面及保存调用。没有上传小程序，没有实测微信登录、支付和真机相册。两轮均核对了未登录任务和文件访问返回 401、缺少同源校验头的网页请求返回 403。收费开关维持关闭。独立测试会话共 34 个网关任务及 22 个 AWS 委托任务按归属核对后已清理，任务编号和分流证据在私有验收报告中保留。

## 域名切换记录

2026-12-19，提交 `d773546`。阿里云保持 `labels-ecc0d20`，AWS 保持 `threads-122b116`。原先域名首页跳到已有应用的登录页，下载页本身已支持 HTTPS。仅在阿里云 `captae-techsync` 的 443 站点增加 `location = /`，通过 `nginx -t` 后平滑加载。其余 26 个 Nginx 文件校验值不变，未重启 API 或下载服务，未修改分流、收费和登录逻辑。

- 本机和 AWS 均验证证书及首页跳转。HTTP 入口先以 308 转 HTTPS，HTTPS 首页以 302 转到 `/captae/` 并返回 200。IP 首页仍转向原应用的 `/login`。网页、控制台入口、JS 和 CSS 与发布文件一致。浏览器会话带 Secure、HttpOnly 和 SameSite=Strict。
- 小程序先用旧配置复现 `device_server_required`，切换后验证登录、任务、预览与文件 URL 全部使用域名。公网空登录请求返回 400，未登录访问配置、任务、预览和文件返回 401。项目和本机私有配置均启用 `urlCheck`，私有配置不提交。维护者确认两项合法域名已登记。
- Node 测试 35 项通过。Python API 测试 116 项通过，跳过 1 项需显式开启的 CLI 测试。JS 语法、WXML、WXSS 和 i18n 检查通过。小程序本机模拟开发者工具、iOS 和 Android 的调用，使用下面六条真实响应回放页面。尚未在微信 IDE 或真机上验证真实登录、系统分享和相册写入，未上传小程序。

按[实链清单](../tests/LIVE-SOURCES.md)逐条提交原始分享链接。执行路径为 HTTPS 网页 API → 阿里云 → AWS。共核验 35 张预览、8 个 JPEG 和 2 个 MP4，原文件均通过 FFprobe 检查与 FFmpeg 全量解码。

| 用例 | 解析 | 浏览器下载与播放验证 | 小程序页面回放 |
| --- | --- | --- | --- |
| IG-01 | 10 图 | 首尾 JPEG 通过 | 10 项预览、2 张保存调用 |
| IG-02 | 短链展开得到 5 图 | 首尾 JPEG 通过 | 5 项预览、2 张保存调用 |
| IG-03 | 11 图、4 视频 | 第 1、2 张 JPEG 和第 6 项 H.264 视频 720×960 通过，图片分享排除视频 | 15 项预览、2 图和 1 视频保存调用 |
| IG-04 | 带索引链接得到 4 图 | 首尾 JPEG 通过 | 4 项预览、2 张保存调用 |
| X-01 | 1 视频 | 720p H.264/AAC，1280×720，8,936,415 字节，播放信息正常 | 1 项预览、画质确认和视频保存调用 |
| X-02 | 匿名访问仍返回 `failed/unavailable` | 无下载入口，未获取媒体，保留受限用例 | 显示失败，无可选素材 |

Chrome 手机视口核对逐张下载的文件哈希、视频尺寸及模拟系统分享参数。部署后从首页进入，在 1440×900 和 390×844 下核对历史、单选、多选、取消选择、缩略图不重载和画质弹窗，电脑直接下载原图，手机打开保存面板。独立会话下两端各 6 个任务均已核对归属并保留本机编号记录。未手动删除生产记录，交由运行中的 worker 按原有期限清理任务和媒体。

仅撤销首页跳转时，先对照当前站点文件与提交 `d773546`，确认没有后续改动，再从 `/opt/captae/rollback/domain-d773546/captae-techsync` 恢复至 `/etc/nginx/sites-available/captae-techsync`。执行 `nginx -t && systemctl reload nginx`，复验原首页、`/captae/` 和 `/v1/jobs`。无需回滚小程序域名或数据库。

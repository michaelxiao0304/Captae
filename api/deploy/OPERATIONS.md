# techsync.cn 部署记录

## 当前临时调试入口

维护者确认备案接入仍在办理，当前 `miniapp/config.js` 使用 `https://101.132.60.65`。请求经过阿里云新建的 `captae-ip` 站点再到 AWS。IP 入口继续使用原默认站点的自签名证书 `/etc/nginx/ssl/ip.crt` 与 `ip.key`；未替换原证书，也未改动默认站点。IP 客户端可能不发送 SNI，TLS 握手由原默认站点提供相同的证书，随后按 Host 匹配新增 IP 站点的路由。

微信开发者工具必须开启“不校验合法域名、TLS 及 HTTPS 证书”，本机私有配置已设置 `urlCheck: false`。该选项不纳入提交。临时入口仅用于开发联调，不作为可发布的小程序合法域名；登录使用真实微信 code，AppSecret 已配置于 AWS，不提供公网模拟登录。后续备案接入通过后，改 `apiBase` 为 `https://techsync.cn`，重新编译并配置微信的 request/downloadFile 域名即可，无需修改后端业务代码。

IP 入口和域名入口共用新增的 `captae-aliyun-routes.conf`。两者到 AWS 的 HTTPS 回源始终校验证书。公网 IP 验收在发送临时令牌之前，用经过 SSH 取得的原证书指纹确认目标身份；开发者工具跳过证书校验的临时配置不具备这项指纹校验能力。

## 请求链路

正式链路：`微信小程序 → HTTPS techsync.cn（阿里云 101.132.60.65）→ HTTPS 3.0.41.193（AWS）→ 127.0.0.1:8787 API → 原有 worker / Captae CLI`

阿里云仅转发 `/v1/`，包括登录、任务及文件接口；保留请求方法、正文、查询参数和 Authorization。文件流直接返回，不启用代理缓存或磁盘缓冲。入口请求体限制为 16 KiB，读取超时为 180 秒。客户端仍按任务状态轮询，无需等待一次 HTTP 请求完成整段下载。

AWS 已有 `2ammoss.com` 证书，SAN 同时包含 `www.2ammoss.com`。新增独立 HTTPS 站点使用后者，阿里云连接固定 IP `3.0.41.193`，发送 `www.2ammoss.com` 的 SNI/Host 并校验证书链和主机名。这个回源域名不需要配置到小程序，也不依赖阿里云对它进行 DNS 解析。原有 `2ammoss.com` 及 IP 站点保留。

阿里云覆盖 X-Real-IP；AWS 仅信任 `101.132.60.65` 提供的该头，使登录限流按真实请求来源计算。API 和 worker 仍使用既有鉴权、任务隔离、文件有效期与进程权限。

## 配置文件与变更范围

| 主机 | 仓库文件 | 新增的服务器路径 |
| --- | --- | --- |
| 阿里云 | `aliyun-techsync.nginx.conf` | `/etc/nginx/sites-available/captae-techsync` 及同名 sites-enabled 链接 |
| 阿里云 | `aliyun-ip.nginx.conf` | `/etc/nginx/sites-available/captae-ip` 及同名 sites-enabled 链接 |
| 阿里云 | `aliyun-routes.nginx.conf` | `/etc/nginx/snippets/captae-aliyun-routes.conf` |
| 阿里云 | `renew-techsync.sh` | `/etc/letsencrypt/renewal-hooks/deploy/captae-techsync`，权限 755 |
| AWS | `aws-techsync.nginx.conf` | `/etc/nginx/sites-available/captae-techsync` 及同名 sites-enabled 链接 |

这些配置针对当前两台已部署机器，不是可覆盖整份 Nginx 配置的模板。阿里云原有 `nginx.conf`、`sites-available/webapp`、`snippets/secretchat-http.conf`、`snippets/secretchat-https.conf`、已有证书和应用均保持不变。新增站点继续引用原有 secretchat HTTPS 路由，非 `/v1/` 请求仍转交原本的 8899 服务。仅 `techsync.cn` 的 HTTP 入口改为跳转 HTTPS，ACME 验证目录除外；其他域名和 IP 的路由不变。

AWS 新站点复用已有 `captae_login` 限流区、`captae-upstream.conf` 和 `captae-jobs.conf`。没有更改原 API/worker 服务、旧站点或 SSH/防火墙规则。本期代码修改仅为小程序 `config.js` 的域名和部署文件；`project.config.json` 中使用者本地的 AppID 及开发者工具配置保留，不纳入此次提交。

部署时先安装公共路由片段，再安装引用它的站点。更新本次新增的站点文件后，先执行 `nginx -t`，通过后执行 `systemctl reload nginx`。需要撤销本次站点时，仅移除对应机器 `/etc/nginx/sites-enabled/captae-techsync` 链接，阿里云另移除 `sites-enabled/captae-ip` 链接，再检查并 reload；原有站点会继续工作。

## 证书与续期

- 阿里云：`/etc/letsencrypt/live/captae-techsync/`，域名 `techsync.cn`，当前证书有效至 2027-03-02。使用既有系统 `certbot.timer`；新增的 deploy hook 只在本证书续期成功后校验并 reload Nginx。
- AWS：复用 `/etc/letsencrypt/live/2ammoss.com/`，当前证书有效至 2027-03-02。使用既有 `captae-cert-renew.timer`，保持原有域名的 DNS 和 HTTP ACME 路由可达。此次未更改该证书或它的续期配置。
- 私钥仅在各自服务器中，未复制到另一台机器或仓库。AppSecret 同样只能存放在 AWS 的 `/etc/captae/wechat.env`。

备案接入恢复后，检查阿里云公网 80 端口的 `/.well-known/acme-challenge/` 路径可达，再执行 `certbot renew --cert-name captae-techsync --dry-run` 验证续期。证书签发成功不代表公网备案接入已经就绪。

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

原配置校验值（用于核对本次变更边界）：

```text
48c6a4ec1e1fd28ccf968490f07e34a1d7f755793b2108a3ed8670b1ee2a0aa2  /etc/nginx/nginx.conf
1ec7b677c94d4c62dded5c0539f5c71759dd24f46e27553b8c7009b52f3149e0  /etc/nginx/sites-available/webapp
2816276bcf803e7b5d31c46865f543d39e39fe507de4caa61043d62e067a9425  /etc/nginx/snippets/secretchat-http.conf
d81c614a694c87dfbb9c81d3c1e5767cb54233d770d2302d5488c4680c6aa194  /etc/nginx/snippets/secretchat-https.conf
7edefad580f2a02d63ca7de1c27c07f08ad351f3aa232f5036c23e9031809fe2  /etc/nginx/ssl/ip.crt
```

## 维护者后续配置

1. 核实 `techsync.cn` 的网站备案已接入阿里云，而不只是域名注册/实名认证或其他接入商的备案。阿里云给出了 [已备案仍被阻断的排查说明](https://help.aliyun.com/zh/icp-filing/basic-icp-service/support/web-site-suddenly-appeared-for-the-record-to-block-or-hang-and-so-on-and-so-forth)。阻断解除后重新验收公网 HTTPS 和证书自动续期。
2. AWS 的 `WECHAT_APP_ID`、`WECHAT_APP_SECRET` 已配置并通过官方接口校验。重新编译小程序，验证真实微信登录；后续如重置 AppSecret，更新 `/etc/captae/wechat.env` 并重启 `captae-api`。未向公网启用模拟登录。
3. 微信公众平台中，将 `https://techsync.cn` 同时加入 request 与 downloadFile 合法域名。开发者工具重新编译，随后使用体验版测试真机登录、图片与视频保存。

# X 帖子访问条件排查（ub-mode）

用户对比的帖子 ID：`2130722471506596181`（langchain）与 `2130641807721808113`。两条都带 `/video/1` 及分享查询参数。

## 实测结果

- 两条链接均通过既有 `source_url` 校验；分享参数被移除，用户名、帖子 ID 和 `/video/1` 保留。
- AWS 使用现有 gallery-dl、yt-dlp 和 Captae CLI，在独立临时工作目录、不带账号 Cookie 的条件下读取元数据。第一条返回一个视频，gallery-dl 标记 sensitive=false，yt-dlp 返回 11 个格式，Captae 返回 4 个清晰度。
- 第二条 gallery-dl 返回 `AbortExtraction: 'Unavailable'`；yt-dlp 返回 `No video could be found in this tweet`；CLI 映射为 `unknown`。去掉 `/video/1` 后结果相同，yt-dlp 的公开 syndication 路径也没有媒体地址。
- 进一步只读检查现有 gallery-dl 所调用的 X 官方 `TweetResultByRestId` 响应。第一条是 `Tweet`，包含媒体 variants；第二条是 `TweetTombstone` → `BlurredMediaTombstone`，平台说明为“Age-restricted adult content”，并要求登录 X 后查看。没有取得该受限帖的媒体地址，没有下载其图片或视频。

## 结论与改动范围

这次是平台对游客的访问限制，不是分享链接规范化循环或 `/video/1` 不受支持。当前匿名服务不能仅靠改写 URL 使第二条可用；是否可以访问取决于 X 接受的登录与访问条件，未作有登录态即一定成功的承诺。

此次仅记录诊断，没有修改业务代码、工具版本、账号凭据、收费设置或服务器配置，也没有创建或清理正式下载任务。没有运行无关 UI/编译回归。ub-mode 的 crapper/dryer/mutator 工具不可用，未宣称执行；没有新增登录功能或尝试绕过平台年龄验证。

检查使用的公开工具资料：[yt-dlp 提取器参数](https://github.com/yt-dlp/yt-dlp#extractor-arguments)。具体结论以 AWS 上的实际接口响应为依据，不以外部讨论推测帖子限制原因。

## 2026-12-20 · AWS 独立 OAuth 测试已暂停

线上网页和小程序仍使用原来的游客流程。API、worker、relay 都不加载此工具，没有 OAuth 回调路由、定时任务或自动回退。补充 X API 额度也不会自动触发请求。

上一轮的只读 OAuth 换令牌成功。两个受限样本和一个公开对照一起查询时，X 返回 HTTP 402 `credits-depleted`，尚未证明账号授权后能否取得媒体。自动撤销返回 400，已在 X 账号的已连接应用中撤销并确认列表为空。补充的撤销重试只做了模拟测试。

### 保留的配置

- [独立脚本](../scripts/x_oauth/probe.py) 只依赖 Python 标准库。AWS 隔离目录为 `~/.captae-x-oauth-test/`，目录权限 0700，文件均为当前用户所有、权限 0600。开发者凭据保留在原有的 `oauth.json`，仅含 `client_id` 和 `client_secret`。另外的 `posts.json` 是 1 至 3 个不同帖子 ID 字符串组成的 JSON 数组。两份配置都不进 Git，不传给生产服务。
- 在该目录中执行 `python3 -I -B probe.py` 只检查本地配置文件并退出。期望结果为 `{"status": "disabled", "configured": true, "posts": 3}`，不验证密钥有效性或余额。
- 等维护者明确恢复验证后，使用 SSH 本地转发将 Mac 的 `127.0.0.1:18787` 连到 AWS 的同一回环地址。在隔离目录执行 `ulimit -c 0 && python3 -I -B probe.py --authorize`，浏览器打开输出的本地起始地址，在 X 官网确认授权。回调为 `http://127.0.0.1:18787/oauth/x/callback`。参数只对本次进程有效，等待授权最多 15 分钟。
- 工具仅请求 `tweet.read users.read`，在内存里处理用户令牌，仅查询一次预设帖子并输出脱敏摘要，不下载媒体。检查 `revoke_http`，若撤销失败，到 X 的已连接应用列表核对并移除本次测试授权。不要将个人授权提供给其他用户或接入线上任务。

### 本次离线检查

1. 用模拟配置复现旧脚本无参数即监听的问题，将启动改为显式参数，并将真实样本移出脚本。
2. `python3 -B -m unittest discover -s scripts/x_oauth` 的 13 项测试通过，覆盖默认关闭、配置权限、会话和 PKCE、取消、拒绝重复、权限范围、额度不足、结果脱敏和撤销。现有 `test_media.py` 的 27 项离线测试及 `python3 scripts/i18n.py check` 通过。环境中未安装 crapper、dryer、mutator。
3. 核对 AWS 隔离脚本摘要，禁止创建网络套接字后执行无参数检查，返回已配置且关闭。端口无监听，线上 API 与 worker 的 PID、启动时间和版本均未改变。本轮只维护隔离工具和文档，未充值、授权、调用 X 或发布业务功能，真实链接验证按要求暂缓。

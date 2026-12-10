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

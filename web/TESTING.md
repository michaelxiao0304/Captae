# 浏览器下载页验证

每次功能改动验收及部署前，还需执行 [Instagram / X 真实链接回归](../api/tests/LIVE-SOURCES.md)：覆盖用户提供的 4 条 Instagram、2 条 X 分享链接，逐条记录结果。下面的本机 fixture 只验证交互，不能替代真实来源解析与下载；链接只有经源站确认失效后才能从常规回归中移除。

图片批量保存另运行 `uv run --with playwright python web/tests/image_save_flow.py`（复用下文回环 fixture）。覆盖原图/GIF 字节、混合选择不含视频、本次批次过滤、一次系统分享、取消/重试、刷新不重复、HTTP 独立文件批量下载与电脑自动下载，网页不再提供 ZIP。可设置 `CAPTAE_TEST_BROWSER=webkit` 验证 WebKit（需先用 Playwright 安装该测试浏览器）。完整记录和浏览器相册限制见 [IMAGE-SAVE-LOG.md](IMAGE-SAVE-LOG.md)。

HTTPS 手机端优先验证「保存到相册」。在 Chrome 和 WebKit 中运行 `image_save_flow.py`，核对 12 张小图在 iPhone 视口只提交一次，安卓 Chrome 视口分两组提交，完整保留次序。取消应停留在当前组，重试不重新取图。系统拒绝分享时应显示独立文件入口。「其他下载方式」仍可展开 iPhone 的逐张下载和安卓的批量文件下载。桌面行为不变。

真机验收时，用 Safari 和安卓 Chrome 从域名入口选 3 张原图，检查系统菜单能否选择相册、最终数量、像素尺寸和动图播放。再用 11 张原图验证分组边界。自动化只模拟分享目标，核对传递的文件与点击时机，实际写入仍由手机和所选应用完成。

从 [域名首页](https://techsync.cn/) 进入后应跳到 `https://techsync.cn/captae/`，检查浏览器请求使用同源的 `/captae/api/`。该页面复用 `api/`，网页已迁移到 React 19 与官方 Liquid Glass 组件。测试前执行 `npm ci --prefix web && npm run build --prefix web`，服务端直接提供已提交的 `web/dist/` 构建文件，无 Node 运行依赖。静态资源采用固定白名单，不能读取服务器文件路径；详见 [DEVELOPMENT.md](DEVELOPMENT.md)。

## 自动验证

```sh
PYTHONPATH=api CAPTAE_TEST_RELAY_HTTP=1 python3 -m unittest discover -s api/tests
node --test miniapp/tests/*.test.js web/tests/*.test.js
```

浏览器完整交互测试使用独立临时数据、FFmpeg 生成的 JPEG/GIF/带音轨 MP4，不接触正式数据。在一个终端启动仅监听本机的素材服务：

```sh
python3 api/tests/serve_browser_fixture.py
```

另一个终端执行（需要 Chrome、FFmpeg 与 uv，Playwright 仅作临时测试工具）：

```sh
uv run --with playwright python web/tests/browser_flow.py
uv run --with playwright python web/tests/video_transfer.py
ENGINE=webkit uv run --with playwright python web/tests/video_transfer.py
uv run --with playwright python web/tests/read_flow.py
uv run --with playwright python web/tests/glass_flow.py
uv run --with playwright python web/tests/button_labels_flow.py
CAPTAE_TEST_BROWSER=webkit uv run --with playwright python web/tests/button_labels_flow.py
```

`video_transfer.py` 使用回环服务生成的 MP4 和模拟的系统分享菜单。核对视频预览、分享取消后重试、下载到文件共用一次完整请求，提前直接下载可中断准备，残缺响应不会用于分享，关闭后释放临时地址。

`read_flow.py` 需要 Chrome 和 Playwright 对应的 WebKit。覆盖桌面和手机尺寸的读取按钮，包含排队、解析中切换历史、重复提交、清空后旧请求迟到，以及解析成功或失败后恢复。

`button_labels_flow.py` 使用本机页面和独立的测试任务，暂停按钮内部动画，检查浅色和深色主题下文字与按钮底色的像素差。覆盖第 1 至 8 张的下载序号、末项禁用、选中数量、分享、电脑批量下载和控制台。它只记录下载点击，实际文件由 `image_save_flow.py` 和真实链接回归核对。

非 macOS 或 Chrome 不在默认路径时用 `CHROME_BIN` 指定浏览器可执行文件。脚本使用独立无界面浏览器，不读取用户的浏览器登录状态。测试结束后 Ctrl-C 停止素材服务，临时数据目录随之删除。

覆盖：读取后即出现图片/GIF/视频首帧缩略图，选择前不显示清晰度，点击下载后弹出画质选择；独立文件下载、GIF 原始帧与音视频轨、320/375/390/430/768/844/1024/1440/1920 像素视口及输入框字号、刷新保留会话、旧轮询结果与新任务并发、断网提示。宽屏核对任务侧栏并排，960 像素以内上下排列；验证方向键移动焦点、空格切换勾选、画质框初始焦点、Esc 关闭及焦点返回，以及手机横屏弹窗不超出屏幕。网页标题和页眉检查为「多媒体助手」。Python 测试额外覆盖跨用户缩略图/文件/ZIP 隔离、国内与 AWS 预览转发、Range 部分读取、同源限制、原微信接口鉴权及真实 GIF 字节保留。

使用 Chrome 的 iPhone/Android UA 与移动视口验证保存弹层、HTTP/无分享能力时的原图及视频打开入口、原生视频 metadata 读取；对系统分享 API 注入测试适配器，验证准备文件后的二次点击以及取消不误报成功。该注入不能证明真实 iOS/安卓系统的相册菜单或最终落盘行为；这些需在真机上手动确认。截图输出到 `/tmp/captae-ios-gallery.png`、`/tmp/captae-android-gallery.png` 和对应 `*-save.png`。

已运行本机及两台服务器的 Python 回归：43 项，42 项通过，1 项需要显式开启真实 CLI 的旧集成测试跳过。包含实际双服务 HTTP、首帧解码、CLI 样片路径边界和 Range 测试。13 项网页/小程序 Node 测试、完整 Chrome 浏览器回归、TypeScript、演示构建及 i18n 检查通过。ub-mode 中的 crapper、dryer、mutator 工具在本会话不可用，未宣称运行这些工具。

生成的测试素材只证明浏览器流程；真实来源另在公网服务提交帖子进行验证，不能用替代引擎的测试宣称平台解析成功。小程序真机保存也不属于这个浏览器测试。

本次尺寸与名称调整先通过新增布局断言复现 768 像素窗口的侧栏挤压，再调整断点、宽屏上限与键盘焦点。完整浏览器回归通过，已查看 1440 像素电脑与手机截图；另外验证英文标题在 320 像素下无横向溢出、小程序初始标题及 `onLoad` 设置的中英文导航标题。13 项 Node 测试、JS 语法、i18n、TypeScript 和演示构建通过。仅前端变更，未重复执行无改动的下载引擎回归。

无媒体结果回归：先复现空解析自动补视频、音频/文档被当成图片、空文件任务进入 ready 等问题，再修正。API 覆盖空结果、仅标题/封面/音频、空列表、旧空任务拒绝下载、AWS 的 `no_media` 保留、GIF 与无缩略图视频不被误拒；网页和小程序验证空结果只显示明确提示，不出现素材选择或下载/保存入口。最终本机与两台服务器各 49 项 Python 测试（48 通过，1 项原有真实 CLI 开关未启用而跳过）、14 项 Node 测试、完整浏览器回归、i18n、JS 语法、TypeScript 和演示构建通过。另用 AWS 独立目录的真实引擎读取 X `jack/status/20`，确认为 `failed/no_media`、无下载条目。

收费回归新增 `web/tests/billing_flow.py`：先以 `CAPTAE_BILLING_FIXTURE=1` 启动原回环 fixture（仅此隔离服务使用测试密码 `fixture-admin`），再执行 `uv run --with playwright python web/tests/billing_flow.py`。不能与 `browser_flow.py` 共用一个 fixture 并行运行，因为收费开关是全局状态；顺序运行，测试结束恢复关闭。覆盖管理登录、生成/绑定/消费 token、空结果不消费、重复使用拒绝、收费关闭、退出失效及 390/768/1440 布局。真实生产初始密码不在 fixture 内；fixture 不支持任何生产付款放行。

本次三处 Python 各 80 项（79 通过、1 项原有可选测试跳过）；Node 16 项、免费浏览器完整流程及收费浏览器流程均通过。支付仅用本地测试密钥和加密回调验证验签/解密/金额/身份/幂等，真实微信商户支付待开通后验收。公网样例、部署、文件与原站点校验见 `api/deploy/OPERATIONS.md`。

缩略图多选与原位保存回归：另顺序执行 `uv run --with playwright python web/tests/selection_flow.py`。验证取消/多选、下载第 1 和 3 项后再下载第 2 项、稳定的文件索引、已下载项不能再选择但可以重复保存、ZIP 仅含已完成项、刷新恢复及手机图片/视频保存界面。保存图片 DOM 引用并统计预览请求，断言选择和下载完成都不会重新挂载或请求缩略图。截图为 `/tmp/captae-batch-desktop.png` 和 `/tmp/captae-batch-mobile.png`。

此轮本机及两台服务器各 87 项 Python（86 通过，1 项原有可选真实 CLI 测试跳过）；17 项 Node、上述三个浏览器流程、i18n、JS 语法、TypeScript 和演示构建通过。国内/海外真实分批下载记录见 `api/deploy/OPERATIONS.md`，不能以浏览器模拟结果宣称真机相册落盘已验收。

读取链接保持位置：手机提交后原本调用 `result.scrollIntoView`，会把页面移到任务卡片。先在隔离 Chrome 中复现提交后滚动值从 0 变为 38，再删除这一行。验证 iPhone 390×844、Android 320×740、电脑 1440×900，首次读取停留 0、再次读取停留 100；输入卡片的屏幕坐标前后完全一致，结果仍显示在其下方。使用原有回环 fixture 和临时浏览器测量脚本，不创建生产下载任务。现有完整浏览器流程、5 项网页 Node 测试、JS 语法、TypeScript 与演示构建通过；只改网页滚动行为，未改 API、下载、收费、小程序或文案。部署与公网静态资源复验见 `api/deploy/OPERATIONS.md`。

Liquid Glass 改版保留原回归行为断言，选择器按 UI SDK 的 checkbox/switch/dialog 语义更新；复选框受控状态使用自动重试断言等待组件同步，不使用固定延时替代校验。官方 38 个源码文件的哈希由 Node 测试核对。新改版结果见 [LIQUID-GLASS-LOG.md](LIQUID-GLASS-LOG.md)。

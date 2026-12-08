# 浏览器下载页验证

当前测试入口：`http://101.132.60.65/captae/`。该页面复用 `api/`，没有新增前端运行依赖或构建步骤；静态资源由浏览器适配层的固定白名单提供，不能读取服务器文件路径。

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
```

非 macOS 或 Chrome 不在默认路径时用 `CHROME_BIN` 指定浏览器可执行文件。脚本使用独立无界面浏览器，不读取用户的浏览器登录状态。测试结束后 Ctrl-C 停止素材服务，临时数据目录随之删除。

覆盖：输入链接、选择素材、准备文件、整组 ZIP 解包、GIF 原始帧与音视频轨、390 像素视口溢出检查、刷新保留会话、旧轮询结果与新任务并发、断网提示。Python 测试额外覆盖跨用户文件/ZIP 隔离、同源限制、原微信接口鉴权及真实 GIF 字节保留。

生成的测试素材只证明浏览器流程；真实来源另在公网服务提交帖子进行验证，不能用替代引擎的测试宣称平台解析成功。小程序真机保存也不属于这个浏览器测试。

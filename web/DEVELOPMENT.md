# 网页开发

下载页 `/captae/` 和管理控制台 `/captae/admin/` 共享 React 19 应用。源码在 `src/`；`save.js` 复用原有文件下载与系统分享逻辑；`model.ts` 管理鉴权、任务轮询和请求幂等。后端仍使用现有 `api/`，运行机器不需要 Node。

```sh
npm ci --prefix web
npm run build --prefix web
npm test --prefix web
```

构建生成 `web/dist/index.html`、`app.js`、`style.css`，三者一起提交、一起部署。API 只提供这三个构建文件与 `web/logo.png` 的固定路由，不公开源码或依赖目录。控制台使用同一入口文件，通过路径选择页面。开发时先启动 `api/tests/serve_browser_fixture.py`，再 `npm run dev --prefix web`；Vite 将同源 API 请求代理到本机 8791。

存图咪的页眉、标签页和主屏幕图标共用 `/captae/logo.png`。换图时同步替换 `web/logo.png` 和 `miniapp/logo.png`，将 `index.html` 和 `src/ui.tsx` 中的 `?v=` 更新为新文件 SHA-256 的前八位，重新构建后连同图片一起部署。

## Liquid Glass

组件来自 `https://github.com/bilalgursen/liquid-glass`，锁定提交与每个文件的 SHA-256 见 `LIQUID-GLASS-SOURCES.json`，MIT 许可原文见 `LIQUID-GLASS-LICENSE`。`src/components/liquid-glass/` 原样保留，不编辑组件或引擎。`vendor.test.js` 验证没有本地改写。UI SDK beta 依赖使用精确版本，升级应独立验证键盘、焦点、滚动、WebKit 和 HTTP/HTTPS 保存行为。

- 按钮和链接：GlassButton；输入框：Field / FieldLabel / GlassInput。
- 素材选择：Checkbox；视频画质：GlassSelect。
- 下载、保存和收费确认：GlassDialog 系列；单图链接：GlassPopover 系列。
- 控制台收费开关：Switch。页面面板、卡片布局使用普通 HTML，遵循 skill 的布局规定，不用 GlassCard 包裹整个页面。
- 通过 props、className 和页面布局适配，不修改组件材质和动效。组件自行处理 WebGL2 不可用与减少动态效果设置。

玻璃引擎需要动态样式，网页 CSP 允许同源脚本与内联样式；未允许内联脚本、eval 或第三方脚本。应用数据仍通过同源授权接口访问。

新增页面文案使用 `t('中文原文')` 并补全 `en.js`；官方组件中的示例文案不作为应用文案。输入清空按钮、弹层标题等实际可见文案由调用处传入。

依赖许可：`python3 scripts/gen-licenses.py --web` 生成 `licenses/npm-web-packages.md`。所有当前运行时依赖为免费开源版本。

测试流程见 [TESTING.md](TESTING.md)，改版与实测记录见 [LIQUID-GLASS-LOG.md](LIQUID-GLASS-LOG.md)。

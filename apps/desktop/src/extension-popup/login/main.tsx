// 「在浏览器里登录」的过渡页的入口（插件里的标签页 popup/login.html#<令牌>）。和工具栏面板一样：界面语言跟插件后台，词表加载好了再画。
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@/theme.css";
import { loadAndSetLang, parseLang, setCatalogs } from "@/i18n";
import { applyTheme, mockTheme } from "@/lib/theme";
import { inExtension, send, setup } from "../bridge";
import { LoginHandoff } from "./LoginHandoff";
import "./login.css";

setCatalogs(import.meta.glob("../../i18n/locales/*/{common,popup}.json", { import: "default" }));

async function pickLang() {
  const code = inExtension ? await send<string>({ t: "lang" }).catch(() => null) : new URLSearchParams(location.search).get("lang") || "zh-CN";
  await loadAndSetLang(parseLang(code) ?? parseLang(navigator.language) ?? "en");
}

// 插件的页面跟随系统的外观；演示构建默认浅色（&theme=dark）
applyTheme(inExtension ? "system" : mockTheme());

setup()
  .then(pickLang)
  .catch((e) => console.error(e))
  .finally(() =>
    createRoot(document.getElementById("root")!).render(
      <StrictMode>
        <LoginHandoff />
      </StrictMode>,
    ),
  );

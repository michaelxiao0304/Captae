// 外观：跟随系统 / 浅色 / 深色。只做一件事：在 <html> 上写 data-theme="light" 或 "dark"，颜色都在 theme.css（affectUI 的组件也认这个属性）。
// 选的是哪一种存在哪：
//   - 桌面端：settings.json 的 theme（空 = 跟随系统）。后端建窗口时就按它定好窗口的外观（src-tauri/src/theme.rs），
//     所以快照还没到时按 prefers-color-scheme 画也是对的，不会先闪一下另一种颜色；
//   - 网页版：这个浏览器自己的偏好（prefs.ts），不进服务器的设置：同一台服务器，手机和电脑可以各用各的；
//   - 插件的几个页面：一律跟随系统。
// 官网（site/）和安装包背景不引用这个文件，一直是浅色。
import { getPref, setPref } from "./prefs";

export type Theme = "system" | "light" | "dark";

const dark = matchMedia("(prefers-color-scheme: dark)");
let picked: Theme = "system";
let shown: ((dark: boolean) => void) | undefined;

/** 桌面端：每次定下来显示哪种外观都告诉窗口，窗口的底色跟着页面走（src-tauri/src/theme.rs 的 theme_shown） */
export const onShown = (f: (dark: boolean) => void) => {
  shown = f;
};

export const parseTheme = (v: unknown): Theme => (v === "light" || v === "dark" ? v : "system");

function paint() {
  const next = picked === "system" ? (dark.matches ? "dark" : "light") : picked;
  const root = document.documentElement;
  shown?.(next === "dark");
  if (root.dataset.theme === next) return;
  // 第一次画之前没有东西要过渡；之后换外观时先把过渡停掉一下，不然带 transition 的控件各自慢慢变色
  const first = !root.dataset.theme;
  if (!first) root.dataset.themeSnap = "";
  root.dataset.theme = next;
  if (first) return;
  void root.offsetWidth;
  // 不用 requestAnimationFrame：窗口被挡住时它不来，标记会一直留着
  window.setTimeout(() => delete root.dataset.themeSnap, 60);
}
dark.addEventListener("change", paint);

export function applyTheme(t: Theme) {
  picked = t;
  paint();
}

/** 网页版：这个浏览器里选的 */
export const webTheme = (): Theme => parseTheme(getPref("theme", "system"));
export function setWebTheme(t: Theme) {
  setPref("theme", t);
  applyTheme(t);
}

/** 演示构建：&theme=dark / system。不带就是浅色，官网里嵌的演示和原来的截图不受看的人的系统影响 */
export const mockTheme = (): Theme => {
  const v = new URLSearchParams(location.search).get("theme");
  return v === "dark" || v === "system" ? v : "light";
};

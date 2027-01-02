//! 外观（设置 › 通用 › 外观）：跟随系统 / 浅色 / 深色，存在 settings.json 的 `theme`（空 = 跟随系统）。
//!
//! 页面的颜色由页面自己换（apps/desktop/src/lib/theme.ts）。这里管页面以外的两样：
//! - 窗口的外观（`set_theme`）：标题栏、菜单、选文件的面板、登录窗口里网站看到的 `prefers-color-scheme` 都跟着它。macOS、Linux 上是整个程序一起换，Windows 上按窗口；
//! - 主窗口的背景色：要和页面的 `--side` 一样。macOS 上播放器的画面挂着时页面不画底、露出来的就是它（player.css 的 `[data-under]`），打开窗口、拉大窗口那一瞬看到的也是它。

use captae_core::Settings;
use std::sync::atomic::{AtomicBool, Ordering};
use tauri::utils::config::Color as ConfigColor;
use tauri::window::Color;
use tauri::{AppHandle, Manager, Theme};

/// theme.css 的 `--side`（浅色、深色），改一边要改另一边。浅色的和 tauri.conf.json 的 backgroundColor 也一样
const SIDE_LIGHT: (u8, u8, u8) = (235, 235, 235);
const SIDE_DARK: (u8, u8, u8) = (20, 20, 21);
/// 登录窗口的底：theme.css 的 `--win`
const WIN_LIGHT: (u8, u8, u8) = (246, 246, 246);
const WIN_DARK: (u8, u8, u8) = (28, 28, 30);

/// 设置里选的；跟随系统（空、不认得的值）是 None
pub fn picked(s: &Settings) -> Option<Theme> {
    match s.theme.as_str() {
        "light" => Some(Theme::Light),
        "dark" => Some(Theme::Dark),
        _ => None,
    }
}

fn pick(t: Theme, light: (u8, u8, u8), dark: (u8, u8, u8)) -> (u8, u8, u8) {
    if t == Theme::Dark {
        dark
    } else {
        light
    }
}

/// 系统现在的外观，建窗口以前就能问。`AppleInterfaceStyle` 只在深色时有（「自动」到了晚上也会写上）
#[cfg(target_os = "macos")]
fn system() -> Option<Theme> {
    use objc2_foundation::{NSString, NSUserDefaults};
    let v = NSUserDefaults::standardUserDefaults().stringForKey(&NSString::from_str("AppleInterfaceStyle"));
    Some(if v.is_some_and(|v| v.to_string() == "Dark") { Theme::Dark } else { Theme::Light })
}

/// 系统现在的外观：设置 › 个性化 › 颜色里的「应用模式」
#[cfg(windows)]
fn system() -> Option<Theme> {
    use winreg::enums::HKEY_CURRENT_USER;
    use winreg::RegKey;
    let k = RegKey::predef(HKEY_CURRENT_USER).open_subkey(r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize").ok()?;
    let light: u32 = k.get_value("AppsUseLightTheme").ok()?;
    Some(if light == 0 { Theme::Dark } else { Theme::Light })
}

/// Linux 上各个桌面记的地方不一样，等窗口建好问它（`paint`）
#[cfg(not(any(target_os = "macos", windows)))]
fn system() -> Option<Theme> {
    None
}

/// 主窗口建起来以前：把外观和背景色写进它的配置，第一次画就是对的。跟随系统时只写背景色，外观留空，系统换了才会跟着换
pub fn before_build<R: tauri::Runtime>(ctx: &mut tauri::Context<R>, s: &Settings) {
    let picked = picked(s);
    let Some(t) = picked.or_else(system) else { return };
    let (r, g, b) = pick(t, SIDE_LIGHT, SIDE_DARK);
    for w in &mut ctx.config_mut().app.windows {
        w.theme = picked;
        w.background_color = Some(ConfigColor(r, g, b, 255));
    }
}

/// 设置里改了外观
pub fn apply(app: &AppHandle, s: &Settings) {
    let t = picked(s);
    for w in app.windows().values() {
        if let Err(e) = w.set_theme(t) {
            tracing::warn!("没能换窗口的外观：{e}");
        }
    }
    paint(app, t);
}

/// 页面现在显示的外观（lib/theme.ts，每次定下来都会说一声），窗口的底色跟着它。
/// macOS 上只能靠它：tao 收到系统的通知就去问 `NSApp.effectiveAppearance`，这时常常还没换过来，读到旧的就不发 `ThemeChanged`，
/// 下一次又会把旧的当成新的发出来（1.1.0 发版前在 macOS 26 上测到：深色里打开播放器，窗口边上一圈是浅灰的）
#[tauri::command]
pub fn theme_shown(app: AppHandle, dark: bool) {
    paint(&app, Some(if dark { Theme::Dark } else { Theme::Light }));
}

/// 系统换了外观（`ThemeChanged`）。设置里选定了浅色或深色的照旧，不跟着变
#[cfg(not(target_os = "macos"))]
pub fn system_changed(app: &AppHandle, t: Theme) {
    let picked = app.try_state::<crate::App>().and_then(|a| picked(&a.core.settings()));
    paint(app, picked.or(Some(t)));
}

/// 最近一次画的是不是深色：登录窗口打开时用（macOS 上问窗口会问到旧的，见 `theme_shown`）
static DARK: AtomicBool = AtomicBool::new(false);

/// 窗口的背景色跟上现在的外观：主窗口，还有开着的登录窗口。`t` 为空时问窗口（跟随系统：打开时、系统换了外观时）
pub fn paint(app: &AppHandle, t: Option<Theme>) {
    let Some(w) = app.get_window("main") else { return };
    let t = t.or_else(|| w.theme().ok()).unwrap_or(Theme::Light);
    DARK.store(t == Theme::Dark, Ordering::Relaxed);
    let (r, g, b) = pick(t, WIN_LIGHT, WIN_DARK);
    if let Some(l) = app.get_window(crate::login::WINDOW) {
        let _ = l.set_background_color(Some(Color(r, g, b, 255)));
    }
    if let Some(bar) = app.get_webview(crate::login::BAR) {
        let _ = bar.set_background_color(Some(Color(r, g, b, 255)));
    }
    let (r, g, b) = pick(t, SIDE_LIGHT, SIDE_DARK);
    #[cfg(target_os = "macos")]
    if crate::player::keep_window_bg(app, (r, g, b)) {
        return;
    }
    let _ = w.set_background_color(Some(Color(r, g, b, 255)));
}

/// 登录窗口的底色（和主窗口现在的外观一样）
pub fn login_background() -> Color {
    let t = if DARK.load(Ordering::Relaxed) { Theme::Dark } else { Theme::Light };
    let (r, g, b) = pick(t, WIN_LIGHT, WIN_DARK);
    Color(r, g, b, 255)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 窗口的背景色和页面的 `--side`、`--win` 对得上（深色那一段在 `:root[data-theme="dark"]` 里）
    #[test]
    fn colors_match_css() {
        let css = include_str!("../../src/theme.css");
        let (light, dark) = css.split_once(":root[data-theme=\"dark\"] {").expect("theme.css 里没有深色那一段");
        let hex = |(r, g, b): (u8, u8, u8)| format!("#{r:02x}{g:02x}{b:02x}");
        for (part, side, win) in [(light, SIDE_LIGHT, WIN_LIGHT), (dark, SIDE_DARK, WIN_DARK)] {
            assert!(part.contains(&format!("--side: {};", hex(side))));
            assert!(part.contains(&format!("--win: {};", hex(win))));
        }
    }

    #[test]
    fn picked_from_settings() {
        let of = |v: &str| picked(&Settings { theme: v.into(), ..Default::default() });
        assert_eq!(of(""), None);
        assert_eq!(of("dark"), Some(Theme::Dark));
        assert_eq!(of("light"), Some(Theme::Light));
        assert_eq!(of("blue"), None);
    }
}

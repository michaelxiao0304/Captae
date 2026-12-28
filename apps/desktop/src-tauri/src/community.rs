//! 用户交流群（微信群、QQ 群）：打开 Captae 时的邀请（中文界面，只弹一次）和「设置 › 关于 Captae」里的入口用（docs/DESIGN.md 第 15.8 节）。
//!
//! 微信群的二维码 7 天就过期，写死在程序里过几天就没用了。所以真正用的那一份放在公开仓库里（`apps/desktop/community.json`，换新码时改它、推上 main 就行，
//! 不用发版），要给用户看的时候才去读一次；读不到（没网、连不上 GitHub）就用编进程序的那一份。过期的微信群不给界面，只剩 QQ 群。
//! 只认微信、QQ 自己的加群链接：仓库里的这个文件万一被改坏，也不会让 Captae 画出别的网站的二维码。

use crate::App;
use serde::{Deserialize, Serialize};
use std::time::Duration;
use tauri::State;

/// 编进程序的那一份
const BUILTIN: &str = include_str!("../../community.json");
const REMOTE: &str = "https://raw.githubusercontent.com/sol1560/Captae/main/apps/desktop/community.json";
/// 等这么久还没读到就用编进程序的那一份：弹窗不为它多等
const WAIT: Duration = Duration::from_secs(4);
const MAX_BYTES: usize = 16 * 1024;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Wechat {
    pub url: String,
    /// 这一天（北京时间）以前有效，`2027-01-02`。和微信二维码图上写的「1月2日前有效」同一个意思，到了这一天就不再给
    pub until: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Qq {
    pub url: String,
    /// 群号
    pub number: String,
}

#[derive(Debug, Clone, PartialEq, Default, Serialize, Deserialize)]
#[serde(default)]
pub struct Community {
    pub wechat: Option<Wechat>,
    pub qq: Option<Qq>,
}

/// 读出来、去掉不能用的：链接不是微信 / QQ 的加群链接、微信群已经过期。`today` 是 `2026-12-27` 这种写法。读不懂时是 None
fn parse(text: &str, today: &str) -> Option<Community> {
    let c: Community = serde_json::from_str(text).ok()?;
    let is_day = |s: &str| s.len() == 10 && s.bytes().enumerate().all(|(i, b)| if i == 4 || i == 7 { b == b'-' } else { b.is_ascii_digit() });
    Some(Community {
        wechat: c.wechat.filter(|w| w.url.starts_with("https://weixin.qq.com/g/") && w.url.len() < 300 && is_day(&w.until) && today < w.until.as_str()),
        qq: c.qq.filter(|q| q.url.starts_with("https://qm.qq.com/") && q.url.len() < 300 && (5..=12).contains(&q.number.len()) && q.number.bytes().all(|b| b.is_ascii_digit())),
    })
}

/// 北京时间的今天：微信二维码的有效期按它算
fn today() -> String {
    let d = (time::OffsetDateTime::now_utc() + time::Duration::hours(8)).date();
    format!("{:04}-{:02}-{:02}", d.year(), u8::from(d.month()), d.day())
}

/// 读公开仓库里的那一份。测试版可以用 `CAPTAE_TEST_COMMUNITY=<地址>` 换成本机的（正式版不认）
async fn remote(http: reqwest::Client) -> Option<String> {
    #[cfg(debug_assertions)]
    let url = std::env::var("CAPTAE_TEST_COMMUNITY").unwrap_or_else(|_| REMOTE.into());
    #[cfg(not(debug_assertions))]
    let url = REMOTE;
    let resp = http.get(url).send().await.ok()?.error_for_status().ok()?;
    if resp.content_length().is_some_and(|n| n > MAX_BYTES as u64) {
        return None;
    }
    let body = resp.text().await.ok()?;
    (body.len() <= MAX_BYTES).then_some(body)
}

/// 现在能加的群。读公开仓库里的那一份，读不到、读不懂就用编进程序的
#[tauri::command]
pub async fn community(app: State<'_, App>) -> Result<Community, String> {
    let day = today();
    let got = tokio::time::timeout(WAIT, remote(app.core.http())).await.ok().flatten().and_then(|t| parse(&t, &day));
    Ok(got.or_else(|| parse(BUILTIN, &day)).unwrap_or_default())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// 编进程序的那一份读得懂、链接都对；QQ 群一直在，微信群到日子就不给了
    #[test]
    fn builtin_is_valid_and_wechat_expires() {
        let raw: Community = serde_json::from_str(BUILTIN).unwrap();
        let until = raw.wechat.as_ref().map(|w| w.until.clone());
        let before = parse(BUILTIN, "2026-12-27").unwrap();
        assert_eq!(before, raw, "文件里写的都通得过检查");
        if let Some(u) = until {
            let on = parse(BUILTIN, &u).unwrap();
            assert_eq!((on.wechat, on.qq), (None, raw.qq), "到了那一天就不再给");
        }
    }

    /// 别的网站的链接、写坏的日期和群号、不是 JSON 的都不给
    #[test]
    fn rejects_what_is_not_a_group_link() {
        let day = "2026-12-27";
        let one = |w: &str, until: &str, q: &str, n: &str| parse(&format!(r#"{{"wechat":{{"url":"{w}","until":"{until}"}},"qq":{{"url":"{q}","number":"{n}"}}}}"#), day).unwrap();
        let (w, q) = ("https://weixin.qq.com/g/AwYAA", "https://qm.qq.com/q/abc");
        assert!(one(w, "2027-01-02", q, "875085064").wechat.is_some_and(|x| x.until == "2027-01-02"));
        for (bad, until) in [("https://weixin.qq.com.evil.example/g/x", "2027-01-02"), ("http://weixin.qq.com/g/x", "2027-01-02"), (w, "2027-1-2"), (w, "明年"), (w, "2026-12-27"), (w, "2026-12-01")] {
            assert_eq!(one(bad, until, q, "875085064").wechat, None, "{bad} {until}");
        }
        for (bad, n) in [("https://qm.qq.com.evil.example/q/x", "875085064"), (q, "87508x064"), (q, "1"), (q, "")] {
            assert_eq!(one(w, "2027-01-02", bad, n).qq, None, "{bad} {n}");
        }
        assert_eq!(parse("<html>404</html>", day), None);
        // 只写了一个、两个都没写：没有的就是没有
        assert_eq!(parse("{}", day), Some(Community::default()));
        assert!(parse(r#"{"wechat":null,"qq":{"url":"https://qm.qq.com/q/abc","number":"875085064"}}"#, day).unwrap().qq.is_some());
    }

    #[test]
    fn today_is_a_day() {
        let d = today();
        assert_eq!((d.len(), &d[4..5], &d[7..8]), (10, "-", "-"));
    }
}

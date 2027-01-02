//! Threads（Meta，threads.com / threads.net）的帖子：粘帖子链接能下视频和图片（2026-12-29；yt-dlp 没有 Threads 的提取器）。
//!
//! 不登录就能读：帖子网页里有几段 `<script type="application/json">`，帖子的数据就在里面，和 Instagram 接口的样子一样
//! （`code` 短编号、`media_type`、`image_versions2.candidates`、`video_versions`、`carousel_media`）。实测下来：
//! - 请求要像浏览器打开网页：带 `Accept: text/html…` 和 `Sec-Fetch-Mode: navigate`。少了哪个都照样回 200，但是网页里没有帖子数据。
//! - 帖子不存在时跳到首页 `/?error=invalid_post`。
//! - `threads.net`、`/t/<短编号>` 会跳到 `threads.com/@<用户名>/post/<短编号>`；用户名写错了也会跳到对的。
//! - 视频的 `video_versions` 有三条，地址是同一个（h264 + aac，带声音，网站给的最大一档）；DASH 清单里的都不比它大，不用。
//! - 图片 `candidates` 里最大的一张就是上传时的尺寸（`original_width`）。
//!
//! 读出来是什么：只有图片 → 图集；一个视频 → 视频；几个视频、图片和视频混着 → 列表，每一项按序号（`item`）再读一次。
//! 帖子自己没有图片和视频时，看它嵌的 Instagram 帖子（`linked_inline_media`），再看引用的帖子（`quoted_post`）。

use crate::engine::gallery::{Gallery, Item};
use crate::engine::ytdlp::{info_from_json, Probed};
use crate::errors::{self, ErrorCode, Failure};
use crate::model::Entry;
use crate::sites::{Cx, Login, Site};
use crate::tr;
use futures_util::future::BoxFuture;
use serde_json::{json, Map, Value};
use std::time::Duration;

const SITE: &str = "Threads";
const HOME: &str = "https://www.threads.com/";
/// 标题最多多少个字（完整的文字放在简介里）
const TITLE_CHARS: usize = 72;

/// 帖子链接里的用户名（没有时是空的）和短编号：`/@<用户名>/post/<短编号>`（后面可以跟 `/media`）、`/t/<短编号>`
fn post_of(url: &str) -> Option<(String, String)> {
    let u = url::Url::parse(url.trim()).ok()?;
    let h = u.host_str()?.trim_start_matches("www.").to_ascii_lowercase();
    if !matches!(u.scheme(), "http" | "https") || !matches!(h.as_str(), "threads.com" | "threads.net") {
        return None;
    }
    let p: Vec<&str> = u.path().split('/').filter(|x| !x.is_empty()).collect();
    let (user, code) = match p.as_slice() {
        [at, "post", code, ..] if at.starts_with('@') || at.starts_with("%40") => (at.trim_start_matches("%40").trim_start_matches('@'), *code),
        ["t", code, ..] => ("", *code),
        _ => return None,
    };
    let ok = |s: &str, extra: &str| s.chars().all(|c| c.is_ascii_alphanumeric() || extra.contains(c));
    (code.len() >= 5 && ok(code, "-_") && ok(user, "._")).then(|| (user.to_string(), code.to_string()))
}

fn page_url(user: &str, code: &str) -> String {
    if user.is_empty() {
        format!("{HOME}t/{code}")
    } else {
        format!("{HOME}@{user}/post/{code}")
    }
}

fn s<'a>(v: &'a Value, k: &str) -> Option<&'a str> {
    v.get(k).and_then(Value::as_str).filter(|x| !x.is_empty())
}
fn n(v: &Value, k: &str) -> u64 {
    v.get(k).and_then(Value::as_u64).unwrap_or(0)
}
fn list<'a>(v: &'a Value, k: &str) -> &'a [Value] {
    v.get(k).and_then(Value::as_array).map(Vec::as_slice).unwrap_or(&[])
}

/// 一组地址（图片的各种尺寸、视频的几条）里最大的那条；一样大的取前面的。只要 https 的
fn biggest(l: &[Value]) -> Option<&Value> {
    l.iter().filter(|c| s(c, "url").is_some_and(|u| u.starts_with("https://"))).rev().max_by_key(|c| n(c, "width") * n(c, "height"))
}

/// 帖子里的一张图或一个视频
#[derive(Debug, Clone, PartialEq)]
struct Media {
    /// 在帖子里排第几（从 1 开始）
    n: u32,
    /// 自己的编号（多张的帖子里每一张都有）
    id: String,
    /// 图片，或者视频的封面
    image: Option<String>,
    video: Option<String>,
    w: u64,
    h: u64,
    dur: Option<f64>,
    /// 视频明说了没有声音
    silent: bool,
}

/// DASH 清单里写的总时长（`mediaPresentationDuration="PT1M36.009S"`）：帖子数据里没有单独的时长
fn dash_duration(v: &Value) -> Option<f64> {
    let t = s(v, "video_dash_manifest")?.split("mediaPresentationDuration=\"PT").nth(1)?.split('"').next()?;
    let (mut total, mut num) = (0.0, String::new());
    for c in t.chars() {
        let k = match c {
            'H' => 3600.0,
            'M' => 60.0,
            'S' => 1.0,
            _ => {
                num.push(c);
                continue;
            }
        };
        total += num.parse::<f64>().ok()? * k;
        num.clear();
    }
    Some(total).filter(|d| *d > 0.0)
}

fn media_of(m: &Value, k: usize) -> Option<Media> {
    let img = biggest(list(m.get("image_versions2").unwrap_or(&Value::Null), "candidates"));
    let vid = biggest(list(m, "video_versions"));
    let main = vid.or(img)?;
    let or = |a: u64, b: &str| if a > 0 { a } else { n(m, b) };
    Some(Media {
        n: k as u32 + 1,
        id: s(m, "pk").or_else(|| s(m, "code")).unwrap_or_default().to_string(),
        image: img.and_then(|c| s(c, "url")).map(str::to_string),
        video: vid.and_then(|c| s(c, "url")).map(str::to_string),
        w: or(n(main, "width"), "original_width"),
        h: or(n(main, "height"), "original_height"),
        dur: vid.and_then(|_| dash_duration(m)),
        silent: m.get("has_audio").and_then(Value::as_bool) == Some(false),
    })
}

/// 帖子自己的图片和视频；一样都没有时看嵌的 Instagram 帖子，再看引用的帖子
fn medias(post: &Value) -> Vec<Media> {
    let own = |p: &Value| -> Vec<Media> {
        let c = list(p, "carousel_media");
        if c.is_empty() {
            media_of(p, 0).into_iter().collect()
        } else {
            c.iter().enumerate().filter_map(|(k, m)| media_of(m, k)).collect()
        }
    };
    let info = post.get("text_post_app_info").unwrap_or(&Value::Null);
    let quoted = info.get("share_info").and_then(|x| x.get("quoted_post"));
    let quoted_inline = quoted.and_then(|q| q.get("text_post_app_info")).and_then(|x| x.get("linked_inline_media"));
    [Some(post), info.get("linked_inline_media"), quoted, quoted_inline].into_iter().flatten().map(own).find(|v| !v.is_empty()).unwrap_or_default()
}

/// 网页里短编号是 `code` 的那条帖子。同一条可能出现几次（有的只有一部分数据），先要有图片或视频的
fn post_in(html: &str, code: &str) -> Option<Value> {
    fn walk(v: &Value, code: &str, found: &mut Option<Value>) -> bool {
        match v {
            Value::Object(m) => {
                if m.get("code").and_then(Value::as_str) == Some(code) && (m.contains_key("media_type") || m.contains_key("image_versions2")) {
                    let good = !medias(v).is_empty();
                    if good || found.is_none() {
                        *found = Some(v.clone());
                    }
                    if good {
                        return true;
                    }
                }
                m.values().any(|x| walk(x, code, found))
            }
            Value::Array(a) => a.iter().any(|x| walk(x, code, found)),
            _ => false,
        }
    }
    let mut found = None;
    let mut rest = html;
    while let Some(at) = rest.find("<script type=\"application/json\"") {
        rest = &rest[at..];
        let Some(open) = rest.find('>') else { break };
        let Some(end) = rest.find("</script>") else { break };
        let body = rest.get(open + 1..end).unwrap_or("");
        rest = &rest[end..];
        // 一页有几十段，只解析提到这条帖子的
        if !body.contains(code) || !body.contains("\"image_versions2\"") {
            continue;
        }
        if serde_json::from_str::<Value>(body).is_ok_and(|j| walk(&j, code, &mut found)) {
            break;
        }
    }
    found
}

/// 帖子的文字、作者、地址
struct Post {
    code: String,
    text: String,
    user: String,
    name: String,
    page: String,
    at: u64,
}

impl Post {
    fn of(v: &Value, user: &str, code: &str) -> Post {
        let u = v.get("user").unwrap_or(&Value::Null);
        let user = s(u, "username").unwrap_or(user).to_string();
        Post {
            code: code.to_string(),
            text: v.get("caption").and_then(|c| s(c, "text")).unwrap_or("").to_string(),
            name: s(u, "full_name").unwrap_or(&user).to_string(),
            page: page_url(&user, code),
            user,
            at: n(v, "taken_at"),
        }
    }

    /// 标题：帖子的文字（太长截断），没写字的用「@用户名 短编号」
    fn title(&self) -> String {
        let t = self.text.split_whitespace().collect::<Vec<_>>().join(" ");
        if t.is_empty() {
            return format!("@{} {}", self.user, self.code);
        }
        if t.chars().count() > TITLE_CHARS {
            format!("{}...", t.chars().take(TITLE_CHARS - 3).collect::<String>())
        } else {
            t
        }
    }
}

/// 图片地址是哪种格式：网站转过的写在参数里（`stp=dst-jpg_e35…`），没转过的看文件名
fn image_ext(u: &str) -> String {
    let Ok(x) = url::Url::parse(u) else { return "jpg".into() };
    let stp = x.query_pairs().find(|(k, _)| k == "stp").map(|(_, v)| v.to_string()).unwrap_or_default();
    let dst = stp.split('_').find_map(|p| p.strip_prefix("dst-")).map(str::to_ascii_lowercase);
    let name = x.path().rsplit_once('.').map(|(_, e)| e.to_ascii_lowercase());
    dst.into_iter().chain(name).map(|e| if e == "jpeg" { "jpg".to_string() } else { e }).find(|e| ["jpg", "png", "webp", "heic", "gif", "avif"].contains(&e.as_str())).unwrap_or_else(|| "jpg".into())
}

/// 一个视频（或者几张里单独的一张图）→ yt-dlp 的信息 JSON（下载走 `--load-info-json`）。
/// `of` 是帖子里一共几个：只有一个时编号用帖子的短编号（插件拿它比对是不是这条帖子），几个里的一个用它自己的编号、标题后面写第几个
fn to_info(p: &Post, m: &Media, of: usize) -> Value {
    let one = of == 1;
    let mut f = Map::new();
    f.insert("format_id".into(), json!("0"));
    f.insert("protocol".into(), json!("https"));
    f.insert("http_headers".into(), json!({"Referer": HOME}));
    let ext = match (&m.video, &m.image) {
        (Some(v), _) => {
            f.insert("url".into(), json!(v));
            f.insert("vcodec".into(), json!("h264"));
            f.insert("acodec".into(), json!(if m.silent { "none" } else { "aac" }));
            "mp4".to_string()
        }
        (None, i) => {
            let i = i.as_deref().unwrap_or_default();
            f.insert("url".into(), json!(i));
            image_ext(i)
        }
    };
    f.insert("ext".into(), json!(ext));
    let title = if one { p.title() } else { format!("{} ({})", p.title(), m.n) };
    let mut info = Map::new();
    for (k, v) in [
        ("_type", json!("video")),
        ("id", json!(if one { &p.code } else { &m.id })),
        ("title", json!(title)),
        ("description", json!(p.text)),
        ("webpage_url", json!(p.page)),
        ("original_url", json!(p.page)),
        ("webpage_url_domain", json!("threads.com")),
        ("extractor", json!(SITE)),
        ("extractor_key", json!(SITE)),
        ("ext", json!(ext)),
        ("epoch", json!(crate::util::now_ms() / 1000)),
        ("uploader", json!(p.name)),
        ("channel", json!(p.name)),
        ("uploader_id", json!(p.user)),
        ("uploader_url", json!(format!("{HOME}@{}", p.user))),
    ] {
        info.insert(k.into(), v);
    }
    if m.w > 0 && m.h > 0 {
        for o in [&mut f, &mut info] {
            o.insert("width".into(), json!(m.w));
            o.insert("height".into(), json!(m.h));
        }
    }
    if let Some(d) = m.dur {
        info.insert("duration".into(), json!(d));
    }
    if let Some(i) = &m.image {
        info.insert("thumbnail".into(), json!(i));
    }
    if p.at > 0 {
        info.insert("timestamp".into(), json!(p.at));
    }
    info.insert("formats".into(), json!([f]));
    Value::Object(info)
}

/// 帖子数据 → 读取结果。`item`：列表里选中的第几个；`gallery`：这台机器收不收图集（手机端不收）
fn to_probed(v: &Value, user: &str, code: &str, item: Option<u32>, gallery: bool) -> Result<Probed, Failure> {
    let p = Post::of(v, user, code);
    let mut all = medias(v);
    let of = all.len();
    let single = |m: &Media, of: usize| {
        let raw = to_info(&p, m, of);
        Probed::Video { info: info_from_json(&raw), raw, playlist: None, extra: vec![] }
    };
    if of == 0 {
        return Err(Failure::new(ErrorCode::NoMedia, tr!("这条帖子里没有图片和视频"), format!("threads: post {code} has no media")));
    }
    if let Some(k) = item {
        return match all.iter().find(|m| m.n == k) {
            Some(m) => Ok(single(m, of)),
            None => Err(errors::by_code(ErrorCode::Unavailable, &p.page, format!("threads: post {code} has no item {k}"))),
        };
    }
    if !gallery {
        all.retain(|m| m.video.is_some());
        if all.is_empty() {
            return Err(errors::image_post(format!("threads: image post {code}")));
        }
    }
    if all.iter().all(|m| m.video.is_none()) {
        let items = all.iter().filter_map(|m| m.image.clone()).map(|url| Item { url, alt: None, live: None }).collect();
        return Ok(Probed::Gallery(Gallery { title: p.title(), author: Some(p.name.clone()), page: p.page.clone(), site: SITE.into(), referer: HOME.into(), items }));
    }
    if let [m] = all.as_slice() {
        return Ok(single(m, of));
    }
    let entries = all
        .iter()
        .map(|m| Entry {
            id: m.id.clone(),
            title: if m.video.is_some() { tr!("第 {n} 个：视频", n = m.n) } else { tr!("第 {n} 个：图片", n = m.n) },
            dur: m.dur,
            thumb: m.image.clone(),
            url: p.page.clone(),
            n: m.n,
            item: Some(m.n),
        })
        .collect();
    Ok(Probed::List { title: Some(p.title()), entries, id: Some(p.code) })
}

/// 打开一次帖子网页，返回落到的地址和网页
async fn fetch(http: &reqwest::Client, u: &str, jar: Option<&crate::login::Jar>) -> Result<(String, String), Failure> {
    // 像浏览器打开网页那样请求，不然网页里没有帖子数据（见文件开头）
    let mut req = http
        .get(u)
        .header("Accept", "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8")
        .header("Accept-Language", "en-US,en;q=0.9")
        .header("Sec-Fetch-Dest", "document")
        .header("Sec-Fetch-Mode", "navigate")
        .header("Sec-Fetch-Site", "none");
    if let Some(j) = jar {
        req = j.apply(req, u, &Default::default());
    }
    let net = |e: String| errors::by_code(ErrorCode::Network, u, format!("threads page: {e}"));
    let work = async {
        let r = req.send().await.map_err(|e| net(e.to_string()))?;
        let (landed, st) = (r.url().to_string(), r.status());
        if st.as_u16() == 429 {
            return Err(errors::by_code(ErrorCode::RateLimited, u, "threads page: HTTP 429"));
        }
        if !st.is_success() && st.as_u16() != 404 {
            return Err(net(format!("HTTP Error {}", st.as_u16())));
        }
        Ok((landed, r.text().await.map_err(|e| net(e.to_string()))?))
    };
    tokio::time::timeout(Duration::from_secs(30), work).await.unwrap_or_else(|_| Err(net("timeout".into())))
}

/// 网页打开了、里面没有这条帖子时怎么报
fn missing(url: &str, landed: &str, code: &str) -> Failure {
    let raw = format!("threads page: post {code} not in page at {landed}");
    let u = url::Url::parse(landed).ok();
    if u.as_ref().is_some_and(|u| u.path().starts_with("/login")) {
        return errors::by_code(ErrorCode::NeedLogin, url, raw);
    }
    // 还停在帖子的地址上，只是没给数据：网站改版了，或者这一次没给全
    if u.as_ref().is_some_and(|u| u.path().contains(code)) {
        return Failure::new(ErrorCode::Unknown, tr!("Threads 的网页里没读到这条帖子，过一会儿再试"), raw);
    }
    Failure::new(ErrorCode::Unavailable, tr!("Threads 说这条帖子看不了：可能已经删了，或者作者的账号不公开"), raw)
}

async fn probe(cx: &Cx<'_>, url: &str) -> Option<Result<Probed, Failure>> {
    let (user, code) = post_of(url)?;
    let page = page_url(&user, &code);
    // 公开的帖子不带登录状态就能读；读不到、又有登录状态时才带上再读一次（作者不公开、自己关注了的）
    let jar = cx.req.auth.map(|a| a.jar()).filter(|j| j.header_for(HOME).is_some_and(|c| !c.is_empty()));
    let gallery = cx.tools.runner.kind() == "desktop";
    let probed = |r: Result<Value, Failure>| r.and_then(|v| to_probed(&v, &user, &code, cx.req.item, gallery));
    let mut res = probed(read(cx.http, &page, &code, None).await);
    // NoMedia 也再读一次：没登录时网页可能只给了帖子的文字
    if jar.is_some() && res.as_ref().is_err_and(|f| matches!(f.code, ErrorCode::NeedLogin | ErrorCode::Unavailable | ErrorCode::Unknown | ErrorCode::NoMedia)) {
        res = probed(read(cx.http, &page, &code, jar.as_ref()).await);
    }
    Some(res)
}

async fn read(http: &reqwest::Client, page: &str, code: &str, jar: Option<&crate::login::Jar>) -> Result<Value, Failure> {
    let (landed, html) = fetch(http, page, jar).await?;
    post_in(&html, code).ok_or_else(|| missing(page, &landed, code))
}

/// Threads 的站点模块。只认帖子链接，个人主页这些照旧交给 yt-dlp（它说不支持）
pub struct Threads;

impl Site for Threads {
    fn key(&self) -> &'static str {
        "threads"
    }

    fn matches(&self, url: &str) -> bool {
        post_of(url).is_some()
    }

    fn login(&self) -> Login {
        Login::Optional
    }

    fn probe<'a>(&'a self, cx: &'a Cx<'a>, url: &'a str) -> BoxFuture<'a, Option<Result<Probed, Failure>>> {
        Box::pin(probe(cx, url))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn img(name: &str, w: u64, h: u64) -> Value {
        json!({"candidates": [
            {"url": format!("https://scontent.cdninstagram.com/v/{name}.jpg?stp=dst-jpg_e35_p720x720_tt6"), "width": w / 2, "height": h / 2},
            {"url": format!("https://scontent.cdninstagram.com/v/{name}.jpg?stp=dst-jpg_e35_tt6"), "width": w, "height": h},
        ]})
    }
    fn vid(name: &str) -> Value {
        let u = format!("https://scontent.cdninstagram.com/o1/{name}");
        json!([{"type": 101, "url": u, "width": 720, "height": 1280}, {"type": 102, "url": u, "width": 720, "height": 1280}])
    }
    fn post(code: &str, extra: Value) -> Value {
        let mut p = json!({"code": code, "pk": "1", "media_type": 19, "taken_at": 1798453378, "image_versions2": {"candidates": []}, "video_versions": null, "carousel_media": null,
            "caption": {"text": "第一行\n第二行"}, "user": {"username": "some.one", "full_name": "Some One"}});
        p.as_object_mut().unwrap().extend(extra.as_object().unwrap().clone());
        p
    }
    fn page(posts: &[Value]) -> String {
        let j = json!({"require": [["x", {"data": {"edges": posts}}]]}).to_string();
        format!("<html><script type=\"application/json\" data-x>{{\"a\":1}}</script><script type=\"application/json\"  data-sjs>{j}</script></html>")
    }
    fn read(html: &str, code: &str, item: Option<u32>) -> Result<Probed, Failure> {
        to_probed(&post_in(html, code).unwrap(), "", code, item, true)
    }

    #[test]
    fn links() {
        let c = |u: &str| post_of(u).map(|(a, b)| format!("{a}|{b}"));
        assert_eq!(c("https://www.threads.com/@nasa/post/Df-IxZ8AgOO?xmt=AQF0"), Some("nasa|Df-IxZ8AgOO".into()));
        assert_eq!(c("https://www.threads.net/@some.one_1/post/Df-IxZ8AgOO/media"), Some("some.one_1|Df-IxZ8AgOO".into()));
        assert_eq!(c("https://threads.net/t/Df-IxZ8AgOO/"), Some("|Df-IxZ8AgOO".into()));
        assert_eq!(c("https://www.threads.com/%40nasa/post/Df-IxZ8AgOO"), Some("nasa|Df-IxZ8AgOO".into()));
        for u in ["https://www.threads.com/@nasa", "https://www.threads.com/search?q=x", "https://threads.com.evil.example/@a/post/Df-IxZ8AgOO", "https://www.threads.com/@a/post/..%2Fx", "ftp://threads.com/t/Df-IxZ8AgOO"] {
            assert_eq!(c(u), None, "{u}");
        }
    }

    #[test]
    fn one_video() {
        let dash = "<MPD type=\"static\" mediaPresentationDuration=\"PT1M36.5S\">";
        let h = page(&[post("AAAAA1", json!({"image_versions2": img("cover", 640, 1136), "video_versions": vid("v1"), "video_dash_manifest": dash, "has_audio": true})), post("BBBBB1", json!({}))]);
        let Probed::Video { info, raw, .. } = read(&h, "AAAAA1", None).unwrap() else { panic!() };
        assert_eq!((raw["id"].as_str(), info.title.as_deref(), info.duration), (Some("AAAAA1"), Some("第一行 第二行"), Some(96.5)));
        assert_eq!((info.width, info.height, info.ext.as_deref()), (Some(720), Some(1280), Some("mp4")));
        assert_eq!(info.webpage_url.as_deref(), Some("https://www.threads.com/@some.one/post/AAAAA1"));
        assert_eq!(raw["formats"][0]["url"], "https://scontent.cdninstagram.com/o1/v1");
        assert_eq!((raw["formats"].as_array().unwrap().len(), raw["formats"][0]["acodec"].as_str()), (1, Some("aac")));
        // 没有图片和视频的帖子
        assert_eq!(read(&h, "BBBBB1", None).unwrap_err().code, ErrorCode::NoMedia);
        assert!(post_in(&h, "CCCCC1").is_none());
    }

    #[test]
    fn images() {
        let h = page(&[
            post("AAAAA1", json!({"image_versions2": img("one", 1280, 840)})),
            post("AAAAA2", json!({"image_versions2": img("a", 2000, 2500), "carousel_media": [{"pk": "11", "image_versions2": img("a", 2000, 2500)}, {"pk": "12", "image_versions2": img("b", 2000, 2500)}]})),
        ]);
        let Probed::Gallery(g) = read(&h, "AAAAA1", None).unwrap() else { panic!() };
        assert_eq!((g.items.len(), g.author.as_deref()), (1, Some("Some One")));
        let Probed::Gallery(g) = read(&h, "AAAAA2", None).unwrap() else { panic!() };
        assert_eq!(g.items.iter().map(|i| i.url.as_str()).collect::<Vec<_>>(), ["https://scontent.cdninstagram.com/v/a.jpg?stp=dst-jpg_e35_tt6", "https://scontent.cdninstagram.com/v/b.jpg?stp=dst-jpg_e35_tt6"]);
        // 手机端不收图集：说是图片帖
        let e = to_probed(&post_in(&h, "AAAAA2").unwrap(), "", "AAAAA2", None, false).unwrap_err();
        assert_eq!(e.reason.as_deref(), Some("image_post"));
    }

    #[test]
    fn mixed() {
        let h = page(&[post("AAAAA1", json!({"image_versions2": img("a", 1204, 1605), "carousel_media": [
            {"pk": "11", "image_versions2": img("a", 1204, 1605)},
            {"pk": "12", "image_versions2": img("b", 720, 960), "video_versions": vid("v2"), "has_audio": false},
            {"pk": "13", "image_versions2": img("c", 720, 960), "video_versions": vid("v3")}]}))]);
        let Probed::List { entries, id, .. } = read(&h, "AAAAA1", None).unwrap() else { panic!() };
        assert_eq!(id.as_deref(), Some("AAAAA1"));
        assert_eq!(entries.iter().map(|e| (e.id.as_str(), e.item)).collect::<Vec<_>>(), [("11", Some(1)), ("12", Some(2)), ("13", Some(3))]);
        // 选了第 1 个：一张图，照原样存；第 2 个：没有声音的视频
        let Probed::Video { info, raw, .. } = read(&h, "AAAAA1", Some(1)).unwrap() else { panic!() };
        assert!(crate::engine::ytdlp::Shape::of(Some(&info)).image);
        assert_eq!((info.title.as_deref(), raw["formats"][0]["url"].as_str()), (Some("第一行 第二行 (1)"), Some("https://scontent.cdninstagram.com/v/a.jpg?stp=dst-jpg_e35_tt6")));
        let Probed::Video { raw, .. } = read(&h, "AAAAA1", Some(2)).unwrap() else { panic!() };
        assert_eq!((raw["id"].as_str(), raw["formats"][0]["acodec"].as_str()), (Some("12"), Some("none")));
        assert!(read(&h, "AAAAA1", Some(9)).is_err());
        // 手机端只列视频，序号不变
        let Probed::List { entries, .. } = to_probed(&post_in(&h, "AAAAA1").unwrap(), "", "AAAAA1", None, false).unwrap() else { panic!() };
        assert_eq!(entries.iter().map(|e| e.n).collect::<Vec<_>>(), [2, 3]);
    }

    /// 帖子自己只有文字：嵌的 Instagram 帖子、引用的帖子里的
    #[test]
    fn inline_and_quoted() {
        let ig = post("IIIII1", json!({"video_versions": vid("ig"), "image_versions2": img("ig", 720, 1280)}));
        let q = post("QQQQQ1", json!({"image_versions2": img("q", 800, 600)}));
        let h = page(&[post("AAAAA1", json!({"text_post_app_info": {"linked_inline_media": ig}})), post("AAAAA2", json!({"text_post_app_info": {"share_info": {"quoted_post": q}}}))]);
        let Probed::Video { raw, .. } = read(&h, "AAAAA1", None).unwrap() else { panic!() };
        assert_eq!((raw["id"].as_str(), raw["formats"][0]["url"].as_str()), (Some("AAAAA1"), Some("https://scontent.cdninstagram.com/o1/ig")));
        assert!(matches!(read(&h, "AAAAA2", None).unwrap(), Probed::Gallery(g) if g.items.len() == 1));
    }

    #[test]
    fn why_missing() {
        let u = "https://www.threads.com/@a/post/AAAAA1";
        assert_eq!(missing(u, "https://www.threads.com/?error=invalid_post", "AAAAA1").code, ErrorCode::Unavailable);
        assert_eq!(missing(u, "https://www.threads.com/login/?next=x", "AAAAA1").code, ErrorCode::NeedLogin);
        assert_eq!(missing(u, u, "AAAAA1").code, ErrorCode::Unknown);
        assert_eq!((image_ext("https://a/x.heic?stp=dst-jpg_e35"), image_ext("https://a/x.webp"), image_ext("https://a/x")), ("jpg".into(), "webp".into(), "jpg".into()));
    }

    /// 真的读：CAPTAE_TEST_THREADS=1 cargo test -p captae-core threads::tests::real -- --nocapture
    #[tokio::test]
    async fn real() {
        if std::env::var("CAPTAE_TEST_THREADS").is_err() {
            return;
        }
        let http = crate::net::build_client(&Default::default());
        for (u, want) in [
            ("https://www.threads.net/@nasa/post/Df-IxZ8AgOO", "video"),
            ("https://www.threads.net/t/DhfR1I-gVFg", "gallery 20"),
            ("https://www.threads.com/@mosseri/post/Dg0aShEEuzX", "list 5"),
            ("https://www.threads.com/@9gag/post/Dgulqz9GlmX", "video"),
        ] {
            let (user, code) = post_of(u).unwrap();
            let v = super::read(&http, &page_url(&user, &code), &code, None).await.unwrap();
            let got = match to_probed(&v, &user, &code, None, true).unwrap() {
                Probed::Video { info, .. } => {
                    println!("{u} {:?} {:?}x{:?} {:?}", info.title, info.width, info.height, info.duration);
                    "video".to_string()
                }
                Probed::Gallery(g) => format!("gallery {}", g.items.len()),
                Probed::List { entries, .. } => format!("list {}", entries.len()),
                _ => String::new(),
            };
            assert_eq!(got, want, "{u}");
        }
        let gone = super::read(&http, "https://www.threads.com/@nasa/post/Df-IxZ8AgQQ", "Df-IxZ8AgQQ", None).await.unwrap_err();
        assert_eq!(gone.code, ErrorCode::Unavailable);
    }
}

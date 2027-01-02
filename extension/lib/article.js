/* 网页文章存成 Markdown：微信公众号文章、X 的长文章、X 的普通帖子（readPost、postMarkdown），其他网页取 <article> / <main> 里正文最多的那块。
 * 在网页里直接读排好版的 DOM（要用 getComputedStyle 判断藏起来的、保留换行的元素），图片地址收集出来交给 content.js 去下载、打包。 */

import { ARTICLE_BODY, quoteOf } from './sites/x.js';

const abs = (u, base) => { try { return new URL(u, base).href; } catch { return ''; } };

/** 这个网页是哪一种文章：'wechat' | 'x' | null（不是我们认识的那两种） */
export function articleKind(loc = location) {
  if (/(^|\.)mp\.weixin\.qq\.com$/.test(loc.hostname) && /^\/s/.test(loc.pathname)) return 'wechat';
  // X 长文有两种打开方式：单独的文章页（/用户名/article/编号），和带着文章的帖子页（/用户名/status/编号，文章嵌在帖子里）
  if (/(^|\.)(x|twitter)\.com$/.test(loc.hostname) && (/\/article\/\d+/.test(loc.pathname) || (typeof document !== 'undefined' && document.querySelector(ARTICLE_BODY)))) return 'x';
  return null;
}

const txt = el => (el?.textContent || '').replace(/\s+/g, ' ').trim();

/** 读出文章：{kind, title, author, date, url, cover, root}；root 是正文所在的元素。读不到正文时 null */
export function readArticle(doc = document, loc = location) {
  const kind = articleKind(loc);
  if (kind === 'wechat') {
    const root = doc.querySelector('#js_content');
    if (!root) return null;
    const date = txt(doc.querySelector('#publish_time')) || '';
    const cover = doc.querySelector('meta[property="og:image"]')?.content || '';
    return { kind, title: txt(doc.querySelector('#activity-name')) || doc.querySelector('meta[property="og:title"]')?.content || doc.title, author: txt(doc.querySelector('#js_name')) || txt(doc.querySelector('.rich_media_meta_nickname')), date, url: canonical(doc, loc), cover, root };
  }
  if (kind === 'x') {
    const root = doc.querySelector(ARTICLE_BODY);
    if (!root) return null;
    // 标题：从正文往上找，第一个包着有字的 h1 的那一层里的 h1（页面上还有 X 自己的空 h1）
    // 旧版网页的标题不是 h1，有自己的 data-testid；正文里的 h1 是小标题，不算
    const view = root.closest('[data-testid="twitterArticleReadView"]') || root.closest('article') || doc;
    const old = view.querySelector('[data-testid="twitter-article-title"]');
    let h1 = old;
    for (let e = root.parentElement; e && e !== doc.body && !h1; e = e.parentElement) h1 = [...e.querySelectorAll('h1')].find(x => txt(x) && !root.contains(x));
    if (!h1) return null;
    // 标题上面那张大图是封面；标题下面一行是 @作者 · 时间
    let box = h1.parentElement;
    // 旧版：标题前面的那张配图（头像在 profile_images 下面，不会取错）
    const cover = (old ? [...view.querySelectorAll('img[src*="pbs.twimg.com/media/"]')].find(i => i.compareDocumentPosition(old) & 4) : box?.querySelector('img'))?.src || '';
    // 作者：网址里的用户名最可靠（标题下那一行的 @用户名 和「2分钟」挨着，文字连在一起分不开）
    const handle = (box?.querySelector('span[class*="middot"] span')?.textContent || '').trim();
    // 帖子页上时间在帖子头上（文章那一栏外面）
    const t = (box?.querySelector('time') || [...(root.closest('article')?.querySelectorAll('time') || [])].find(x => !root.contains(x)))?.getAttribute('datetime') || '';
    const user = (loc.pathname.match(/^\/(\w{1,15})\/(?:article|status)\//) || [])[1];
    return { kind, title: txt(h1), author: user ? '@' + user : /^@\w{1,15}$/.test(handle) ? handle : '', date: t ? t.slice(0, 10) : snowflakeDate(loc.pathname), url: loc.href.split('?')[0], cover: bigImage(cover), root };
  }
  return readGeneric(doc, loc);
}

/** 网页上没有 <time>（帖子页里的长文就没有）时，从网址里的帖子或文章编号算日期：X 的编号是雪花编号，高位是从 2010-11-04 起的毫秒数 */
function snowflakeDate(path) {
  const id = (path.match(/\/(?:status|article)\/(\d{15,})/) || [])[1];
  if (!id) return '';
  return new Date(snowflake(id)).toISOString().slice(0, 10);
}
/** 雪花编号 → 毫秒数；不是雪花编号（太短，2010 年 11 月以前的帖子）是 0 */
export const snowflake = id => (/^\d{15,}$/.test(id || '') ? Number(BigInt(id) >> 22n) + 1288834974657 : 0);

function canonical(doc, loc) {
  return doc.querySelector('meta[property="og:url"]')?.content || doc.querySelector('link[rel="canonical"]')?.href || loc.href;
}

/** 其他网页：<article>、<main>、[role=main] 里段落文字最多的那一块 */
function readGeneric(doc, loc) {
  const cands = [...doc.querySelectorAll('article, main, [role="main"], .post, .entry-content, .article, #content')];
  let best = null, score = 0;
  for (const c of cands) {
    const s = [...c.querySelectorAll('p')].reduce((n, p) => n + (p.textContent || '').trim().length, 0);
    if (s > score) { best = c; score = s; }
  }
  if (!best || score < 200) return null;
  const h1 = best.querySelector('h1') || doc.querySelector('h1');
  return {
    kind: 'page',
    title: doc.querySelector('meta[property="og:title"]')?.content || txt(h1) || doc.title,
    author: doc.querySelector('meta[name="author"]')?.content || '',
    date: (doc.querySelector('meta[property="article:published_time"]')?.content || doc.querySelector('time[datetime]')?.getAttribute('datetime') || '').slice(0, 10),
    url: canonical(doc, loc),
    cover: '',
    root: best,
    skipTitle: h1 && best.contains(h1) ? h1 : null,
  };
}

/* ---------------- X 的普通帖子 ----------------
 * 从网页上读，不用接口：私密帖子接口读不到，超过 280 字的长帖接口只给前一段。
 * 正文是 [dir=auto].whitespace-pre-wrap（旧版 data-testid="tweetText"）；引用的帖子是里面嵌着的 <article>，它自己的正文、图片不能算到外面这条头上。 */

/** 旧版网页正文里的 emoji 是一张图，字在 alt 上（新版是文字） */
export const EMOJI = /\/\/abs(?:-\d)?\.twimg\.com\/emoji\//;
/** 元素里的文字，emoji 图换成字，不算按钮 */
export function plainText(el) {
  const c = el.cloneNode(true);
  c.querySelectorAll('button').forEach(b => b.remove());
  c.querySelectorAll('img').forEach(i => { if (EMOJI.test(i.getAttribute('src') || '')) i.replaceWith(i.alt || ''); });
  return c.textContent;
}
/** 这条帖子自己的元素：引用的帖子里的不算 */
export const own = (a, sel) => { const q = quoteOf(a); return [...a.querySelectorAll(sel)].filter(e => !q || !q.contains(e)); };

/** 这条帖子自己的正文元素；只有图片、视频的帖子没有 */
export const postText = a => own(a, '[data-testid="tweetText"], [dir="auto"].whitespace-pre-wrap')[0] || null;

/** 信息流里的长帖只显示前一段，正文元素最后是一个「显示更多」按钮，点了原地展开；旧版网页的在正文外面。没有折叠时 null（不认文字：随 X 的界面语言变） */
export function moreButton(a) {
  const old = own(a, '[data-testid="tweet-text-show-more-link"]')[0];
  if (old) return old;
  const el = postText(a);
  const b = el && [...el.querySelectorAll('button')].pop();
  const s = b ? txt(b) : '';
  return s && txt(el).endsWith(s) ? b : null;
}

/** 帖子里是一张 X 长文的卡片（信息流里）：整张卡片是指向这条帖子的链接。正文不在这一页上，要打开才有 */
export const articleCard = (a, id) => own(a, `a[href$="/status/${id}"]`).some(l => l.querySelector('img'));

/** 帖子 → {kind, title, author, date, url, cover, noHeading}。p：{url, user, key}（站点模块 x.js 的 note） */
export function readPost(a, p) {
  // 标题只写在文件头、用作文件名：正文第一行就是它，不再另起一行标题
  const el = postText(a);
  let first = '';
  if (el) {
    first = plainText(el).split('\n').map(s => s.replace(/\s+/g, ' ').trim()).find(Boolean) || '';
  }
  const cps = Array.from(first);
  return {
    kind: 'post', title: cps.length > 60 ? cps.slice(0, 60).join('').trim() + '…' : first || `@${p.user} ${p.key}`,
    author: '@' + p.user, date: snowflakeDate(new URL(p.url).pathname), url: p.url, cover: '', noHeading: true,
  };
}

/** 引用的帖子是哪条 → {user, id, url}；没有引用、认不出时 null。它自己里面常常没有链接，地址在外面那层盖满整块的链接上 */
export function quotedPost(a) {
  const q = quoteOf(a);
  const m = q && [...(q.closest('[role="link"]') || q).querySelectorAll('a[href*="/status/"]')].map(l => (l.getAttribute('href') || '').match(/\/(\w{1,15})\/status\/(\d+)/)).find(Boolean);
  return m ? { user: m[1], id: m[2], url: `https://x.com/${m[1]}/status/${m[2]}` } : null;
}

/** 引用的帖子的正文像是只有前一段：X 在引用框里只放长帖的前 280 个字符（按它的算法，中文、emoji 算两个，链接算 23 个），断在词或链接前面，
 *  没有「显示更多」，网页上也没有别的记号，只能按长度估。2026-12-28 在真的 X 上量，断开的多在 246～279。译文（X 不写 lang）比原文短，门槛低一些 */
export function looksCut(el) {
  let s = plainText(el).trim(), n = 0;
  for (const a of el.querySelectorAll('a[href*="//t.co/"]')) { s = s.replace(a.textContent, ''); n += 23; }
  for (const c of s) n += /[\u0000-\u10ff\u2000-\u200d\u2010-\u201f\u2032-\u2037]/.test(c) ? 1 : 2;
  return n >= (el.lang ? 245 : 200);
}

/** 帖子的正文、图片、视频、链接卡片和引用的帖子 → {md, images}，和 toMarkdown 一样，图片的地址先写成占位。
 *  photos：帖子元素 → 图片地址（x.js 的 images）；orig：网页上显示的是译文时，读到的原文（toMarkdown 的结果），label 是 X 写的「翻译自 英语」 */
export function postMarkdown(a, { url, photos, orig = null, label = '' }) {
  const images = [];
  const img = (u, alt = '') => { images.push({ url: u, alt: '' }); return `![${alt}](\u0000IMG${images.length - 1}\u0000)`; };
  // toMarkdown 的图片从 0 编号：并到这里的 images 里，换成新的编号
  const body = r => r.md.replace(/\u0000IMG(\d+)\u0000/g, (_, i) => `\u0000IMG${images.push(r.images[+i]) - 1}\u0000`);
  const mid = u => (String(u).match(/\/media\/([\w-]+)/) || [])[1] || u;
  const q = quoteOf(a);
  // 旧版网页引用的帖子不是 <article>，photos 认不出它，图片会算到外面这条头上：自己取，再从外面去掉
  const inQuote = q && q.tagName !== 'ARTICLE' ? own(q, 'img[src*="pbs.twimg.com/media/"]').map(i => i.src) : null;
  const pics = art => {
    if (!inQuote) return photos(art);
    return art === q ? inQuote.map(bigImage) : photos(art).filter(u => !inQuote.some(x => mid(x) === mid(u)));
  };
  const one = (art, link) => {
    const el = postText(art);
    const parts = el ? [body(toMarkdown(el)) + (art === q && looksCut(el) ? ` […](${link})` : '')] : [];
    // 有的视频封面也是 /media/ 的图，播放器里另有一张同样的 <img>：下面按视频写，不再算配图
    const videos = own(art, 'video'), posters = videos.map(v => mid(v.poster || ''));
    for (const u of pics(art)) if (!posters.includes(mid(u))) parts.push(img(u));
    for (const v of videos) parts.push(v.poster ? `[${img(v.poster, '▶')}](${link})` : `[▶](${link})`);
    // 链接卡片：X 会把正文结尾的那个链接收进卡片里，不写出来就丢了
    const card = own(art, 'a[href^="http"]').find(l => l.querySelector('img[src*="/card_img/"]') && txt(l));
    if (card) parts.push(`[${txt(card).replace(/([\\`*_[\]])/g, '\\$1')}](${card.href.replace(/\)/g, '%29')})`);
    return parts;
  };
  const parts = one(a, url);
  if (orig) parts.splice(postText(a) ? 1 : 0, 0, '---', body(orig));
  if (label) parts.unshift(`*${label.replace(/\*/g, '')}*`);
  if (q) {
    const p = quotedPost(a), link = p ? p.url : '';
    const who = p ? p.user : (txt(q.querySelector('[data-testid="User-Name"]')).match(/@(\w{1,15})/) || [])[1];
    const at = who ? '@' + who.replace(/_/g, '\\_') : '';
    const text = [p ? `[${at}](${link})` : at, ...one(q, link || url)].filter(Boolean).join('\n\n');
    parts.push(text.split('\n').map(l => l.trim() ? '> ' + l : '>').join('\n'));
  }
  return { md: parts.filter(Boolean).join('\n\n'), images };
}

/** X 的配图要大图；其他原样 */
export const bigImage = u => {
  if (!/pbs\.twimg\.com\/media\//.test(u)) return u;
  const path = u.split('?')[0];
  return path + (/\.\w+$/.test(path) ? '?name=large' : '?format=jpg&name=large');
};

/* ---------------- HTML → Markdown ---------------- */

const SKIP = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA', 'FORM', 'NAV', 'svg', 'SVG', 'CANVAS', 'OBJECT', 'MPVOICE', 'MP-COMMON-PROFILE']);
const BLOCK = new Set(['P', 'DIV', 'SECTION', 'ARTICLE', 'HEADER', 'FOOTER', 'ASIDE', 'FIGURE', 'MAIN', 'CENTER', 'DL', 'DT', 'DD', 'ADDRESS', 'DETAILS', 'SUMMARY']);

/** 正文元素 → {md, images: [{url, alt}]}。图片的地址在 md 里先写成占位 \u0000IMG{n}\u0000，下载好以后再换成本地路径或原地址（finishImages） */
export function toMarkdown(root, { base = location.href, skip } = {}) {
  const images = [];
  const imgIndex = new Map();
  const ws = new WeakMap();
  const pre = el => {
    if (!el || el.nodeType !== 1) return false;
    if (!ws.has(el)) { let v = false; try { v = /^pre/.test(getComputedStyle(el).whiteSpace); } catch { /* 不在页面里 */ } ws.set(el, v); }
    return ws.get(el);
  };
  const hidden = el => {
    try { const s = getComputedStyle(el); return s.display === 'none' || s.visibility === 'hidden'; } catch { return false; }
  };
  const escText = s => s.replace(/([\\`*_[\]])/g, '\\$1');

  function image(el) {
    const raw = el.getAttribute('data-src') || el.getAttribute('data-original') || el.currentSrc || el.getAttribute('src') || '';
    // X 的头像（文章里嵌着的帖子带着）不要
    if (EMOJI.test(raw)) return escText(el.alt || '');
    if (!raw || /^data:/.test(raw) || /pbs\.twimg\.com\/profile_images\//.test(raw)) return '';
    // 小图标、表情、占位的 1 像素图不要
    // 还没滚到、没读进来的图（公众号先放一张 1 像素的占位图，真地址在 data-src）：看它自己写的尺寸，不看占位图的
    const lazy = /^data:/.test(el.getAttribute('src') || '') || !el.complete || !el.naturalWidth;
    const w = (lazy ? +el.dataset.w : el.naturalWidth) || +el.getAttribute('width') || 0;
    const hh = (lazy ? 0 : el.naturalHeight) || +el.getAttribute('height') || 0;
    if ((w && w < 40) || (hh && hh < 40)) return '';
    const url = bigImage(abs(raw, base));
    if (!url) return '';
    if (!imgIndex.has(url)) { imgIndex.set(url, images.length); images.push({ url, alt: (el.alt || '').trim() }); }
    return `![${escText((el.alt || '').trim())}](\u0000IMG${imgIndex.get(url)}\u0000)`;
  }

  /** 行内：返回一段文字（可能带 \n 硬换行） */
  function inline(node, ctx) {
    let out = '';
    for (const c of node.childNodes) {
      if (c.nodeType === 3) {
        let s = c.nodeValue;
        if (ctx.code) out += s;
        else if (pre(c.parentElement)) out += escText(s).replace(/\n/g, '  \n');
        else out += escText(s.replace(/\s+/g, ' '));
        continue;
      }
      if (c.nodeType !== 1 || SKIP.has(c.tagName) || c === skip) continue;
      if (hidden(c)) continue;
      const tag = c.tagName;
      if (tag === 'BR') { out += '  \n'; continue; }
      if (tag === 'IMG') { out += image(c); continue; }
      if (BLOCK.has(tag) || /^(H[1-6]|UL|OL|LI|BLOCKQUOTE|PRE|TABLE|HR)$/.test(tag)) {
        // 行内里套了块（微信常见：<span><section>…）：当成换行
        const b = blocks(c, ctx).trim();
        if (b) out += '\n\n' + b + '\n\n';
        continue;
      }
      const wrap = (m, s) => { const t = s.trim(); if (!t) return s; const lead = s.match(/^\s*/)[0], tail = s.match(/\s*$/)[0]; return lead + m + t + m + tail; };
      const inner = () => inline(c, ctx);
      const fw = parseInt(c.style?.fontWeight, 10) || (c.style?.fontWeight === 'bold' ? 700 : 0);
      if ((tag === 'STRONG' || tag === 'B' || fw >= 600) && !ctx.bold) { out += wrap('**', inline(c, { ...ctx, bold: true })); continue; }
      if ((tag === 'EM' || tag === 'I' || c.style?.fontStyle === 'italic') && !ctx.em) { out += wrap('*', inline(c, { ...ctx, em: true })); continue; }
      if (tag === 'DEL' || tag === 'S' || tag === 'STRIKE') { out += wrap('~~', inner()); continue; }
      if (tag === 'CODE' || tag === 'KBD') { const s = inline(c, { ...ctx, code: true }); out += s.includes('`') ? '`` ' + s + ' ``' : '`' + s + '`'; continue; }
      if (tag === 'A') {
        let href = abs(c.getAttribute('href') || '', base);
        // X 的链接都是 t.co 短链，原来的地址在 title 上
        if (/^https?:\/\/t\.co\//.test(href) && /^https?:\/\/\S+$/.test(c.title || '')) href = c.title;
        const s = inner();
        if (!s.trim()) continue;
        if (!href || /^javascript:/.test(href) || s.includes('![')) { out += s; continue; }
        out += `[${s.trim()}](${href.replace(/\)/g, '%29')})`;
        continue;
      }
      if (tag === 'IFRAME') { const src = c.getAttribute('data-src') || c.src; if (src) out += `[▶](${abs(src, base)})`; continue; }
      out += inner();
    }
    return out;
  }

  /** 块：返回用空行隔开的几段 */
  function blocks(node, ctx) {
    const parts = [];
    let buf = '';
    const flush = () => { const s = buf.replace(/[ \t]+\n/g, m => m.endsWith('  \n') ? m : '\n').trim(); if (s) parts.push(s); buf = ''; };
    for (const c of node.childNodes) {
      if (c.nodeType === 3) { buf += inline({ childNodes: [c] }, ctx); continue; }
      if (c.nodeType !== 1 || SKIP.has(c.tagName) || c === skip || hidden(c)) continue;
      const tag = c.tagName;
      const h = tag.match(/^H([1-6])$/);
      if (h) { flush(); const s = inline(c, ctx).replace(/\s*\n\s*/g, ' ').trim(); if (s) parts.push('#'.repeat(+h[1]) + ' ' + s); continue; }
      if (tag === 'UL' || tag === 'OL') { flush(); const s = list(c, ctx, tag === 'OL'); if (s) parts.push(s); continue; }
      if (tag === 'BLOCKQUOTE') { flush(); const s = blocks(c, ctx).trim(); if (s) parts.push(s.split('\n').map(l => '> ' + l).join('\n').replace(/> $/gm, '>')); continue; }
      if (tag === 'PRE') { flush(); const code = c.innerText.replace(/\n+$/, ''); const lang = (c.querySelector('code')?.className.match(/language-([\w+-]+)/) || [])[1] || ''; const fence = code.includes('```') ? '~~~' : '```'; parts.push(fence + lang + '\n' + code + '\n' + fence); continue; }
      if (tag === 'HR') { flush(); parts.push('---'); continue; }
      if (tag === 'TABLE') { flush(); const s = table(c, ctx); if (s) parts.push(s); continue; }
      if (tag === 'FIGCAPTION') { flush(); const s = inline(c, ctx).trim(); if (s) parts.push('*' + s.replace(/\*/g, '') + '*'); continue; }
      if (BLOCK.has(tag) || tag === 'LI') { flush(); const s = blocks(c, ctx).trim(); if (s) parts.push(s); continue; }
      buf += inline({ childNodes: [c] }, ctx);
    }
    flush();
    return parts.join('\n\n');
  }

  /** 列表：里面一层的列表照样是一个块，接在这一项的文字下面、缩进 3 格（「1. 」的宽度，「- 」也够） */
  function list(el, ctx, ordered) {
    let i = +(el.getAttribute('start') || 1);
    const rows = [];
    for (const li of el.children) {
      if (li.tagName !== 'LI' || hidden(li)) continue;
      const mark = ordered ? `${i++}. ` : '- ';
      // 这一项的文字和里面一层的列表之间不要空行（不然会变成「松散列表」，每项之间都空一行）
      const body = blocks(li, ctx).trim().replace(/\n\n(?=(?:- |\d+\. ))/g, '\n');
      if (!body) continue;
      const lines = body.split('\n');
      rows.push(mark + lines[0] + lines.slice(1).map(l => '\n' + (l.trim() ? '   ' + l : '')).join(''));
    }
    return rows.join('\n');
  }

  function table(el, ctx) {
    const rows = [...el.querySelectorAll('tr')].map(tr => [...tr.children].filter(c => /^T[HD]$/.test(c.tagName)).map(c => inline(c, ctx).replace(/\s*\n\s*/g, ' ').replace(/\|/g, '\\|').trim()));
    const n = Math.max(0, ...rows.map(r => r.length));
    if (!n) return '';
    const line = r => '| ' + Array.from({ length: n }, (_, i) => r[i] || '').join(' | ') + ' |';
    return [line(rows[0]), '| ' + Array(n).fill('---').join(' | ') + ' |', ...rows.slice(1).map(line)].join('\n');
  }

  const md = blocks(root, {})
    .replace(/\u00a0/g, ' ')
    // 只有空格的行（连着两个 <br> 留下的）当空行；段落最后的硬换行去掉
    .replace(/^[ \t]+$/gm, '')
    .replace(/ {2}\n(?=\n)/g, '\n')
    .replace(/ {2}$/, '')
    .replace(/\n{3,}/g, '\n\n')
    // 空的强调（** **）去掉
    .replace(/\*\*\s*\*\*/g, '')
    .trim();
  return { md, images };
}

/** 占位换成图片的地址：local[i] 有就用本地路径，没有用原地址 */
export function finishImages(md, images, local = []) {
  return md.replace(/\u0000IMG(\d+)\u0000/g, (_, i) => local[+i] || images[+i]?.url || '');
}

/** 文件头（YAML，Obsidian 之类认识）+ 标题（帖子没有标题，noHeading） */
export function frontMatter(a) {
  const q = s => JSON.stringify(String(s || ''));
  const lines = ['---', `title: ${q(a.title)}`];
  if (a.author) lines.push(`author: ${q(a.author)}`);
  if (a.date) lines.push(`date: ${q(a.date)}`);
  lines.push(`source: ${q(a.url)}`, '---', '', ...(a.noHeading ? [''] : [`# ${a.title}`, '', '']));
  return lines.join('\n');
}

/** 文件名里不能有的字符换掉，最长 80 个字 */
export const safeName = s => (String(s || '').replace(/[\\/:*?"<>|\u0000-\u001f]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 80).replace(/[\s.]+$/, '') || 'article');

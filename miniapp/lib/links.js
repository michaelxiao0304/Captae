// Only the first URL leaves the device. Keep query strings and signed parameters intact.
function shareLink(text) {
  const link = text.match(/https?:\/\/[^\s\u200b<>"【】「」（），。！？、；：]+/i)?.[0]
  return link?.replace(/[.,;!?)\]]+$/, '').replace(/^https?:/i, scheme => scheme.toLowerCase()) || ''
}

// Display and consent only. The server validates each URL and decides where to process it.
const sources = [
  ['bilibili', /^(?:(?:m\.)?bilibili\.com|b23\.tv)$/],
  ['xhs', /^(?:xiaohongshu\.com|rednote\.com|xhslink\.(?:cn|com))$/],
  ['douyin', /^(?:(?:v\.)?douyin\.com|iesdouyin\.com)$/],
  ['weibo', /^(?:m\.)?weibo\.(?:com|cn)$/],
  ['x', /^(?:x|twitter)\.com$/],
  ['instagram', /^instagram\.com$/],
  ['threads', /^threads\.(?:com|net)$/],
  ['tiktok', /^(?:vt\.|vm\.)?tiktok\.com$/],
]

function platform(link) {
  const host = link.match(/^https?:\/\/(?:www\.)?([^/]+)\//i)?.[1].toLowerCase()
  return sources.find(([, pattern]) => pattern.test(host))?.[0]
}

function usesAWS(link) {
  return ['x', 'instagram', 'threads', 'tiktok'].includes(platform(link))
}

// A public first-party image, never a user-supplied download URL or server task ID.
const example = { id: 'cuntumi-example', url: 'https://techsync.cn/captae/logo.png' }

module.exports = { shareLink, platform, usesAWS, example }

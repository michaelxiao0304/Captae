export function isMobile(nav) {
  return /Android|iPhone|iPad|iPod/i.test(nav.userAgent || '') ||
    (/Macintosh/i.test(nav.userAgent || '') && nav.maxTouchPoints > 1)
}

export function canShareFiles(nav, secure, file) {
  if (!secure || !nav.share || !nav.canShare || !file) return false
  try { return nav.canShare({ files: [file] }) } catch { return false }
}

// Call synchronously from the second tap, after the file has finished loading.
export function shareFile(nav, file) {
  return nav.share({ files: [file] }).then(() => 'shared', error => {
    if (error.name === 'AbortError') return 'cancelled'
    throw error
  })
}

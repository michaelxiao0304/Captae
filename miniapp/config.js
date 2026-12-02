// Temporary DevTools entry; use https://techsync.cn after ICP access is approved.
// The existing IP certificate is self-signed: DevTools URL/TLS checking must be off.
// iOS cannot use this self-signed endpoint; a trusted HTTPS domain is required.
// Clear apiBase only when using the local development server in WeChat DevTools.
module.exports = { apiBase: 'https://101.132.60.65', simulatorBase: 'http://127.0.0.1:8787' }

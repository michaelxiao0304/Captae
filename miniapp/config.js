// Register apiBase for request and downloadFile, plus its wss:// host for socket.
// Clear apiBase only when using the local development server in WeChat DevTools.
module.exports = {
  apiBase: 'https://techsync.cn',
  simulatorBase: 'http://127.0.0.1:8787',
  // Match the upload version. WeChat only reports a version for release builds.
  buildVersion: '2.1.5',
}

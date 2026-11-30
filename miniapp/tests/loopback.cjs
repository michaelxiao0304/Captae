// The Python integration test starts the real API. Only native WeChat calls are substituted on Node.
const assert = require('node:assert/strict')
const { createClient } = require('../lib/client')

const [base, id] = process.argv.slice(2)
const saved = []
const file = async (url, options, asBytes) => {
  const res = await fetch(url, options)
  if (asBytes) return { statusCode: res.status, tempFilePath: Buffer.from(await res.arrayBuffer()) }
  return { statusCode: res.status, data: await res.json() }
}
const platform = {
  request({ url, method, data, header, success, fail }) {
    file(url, { method, headers: header, body: data && JSON.stringify(data) }, false).then(success, fail)
  },
  downloadFile({ url, header, success, fail }) { file(url, { headers: header }, true).then(success, fail) },
  saveImageToPhotosAlbum({ filePath, success }) { assert.equal(filePath.readUInt16BE(), 0xffd8); saved.push('image'); success() },
  saveVideoToPhotosAlbum({ filePath, success }) { assert.equal(filePath.toString('ascii', 4, 8), 'ftyp'); saved.push('video'); success() },
}
;(async () => {
  const api = createClient(platform, base, true)
  const { jobs } = await api.request('GET', '/jobs')
  const job = jobs.find(j => j.id === id)
  assert.equal(job.state, 'ready')
  for (const [index, f] of job.files.entries()) await api.save(id, index, f.kind)
  assert.deepEqual(saved, ['image', 'video'])
})().catch(err => { console.error(err); process.exitCode = 1 })

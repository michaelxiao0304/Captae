import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isMobile, isAppleMobile, canShareFiles, shareFile, imageFiles, imageFileUrl, loadImageFiles } from '../save.js'

test('mobile saving includes iPad desktop mode without treating a touch PC as a phone', () => {
  assert.equal(isMobile({ userAgent: 'iPhone' }), true)
  assert.equal(isMobile({ userAgent: 'Android' }), true)
  assert.equal(isMobile({ userAgent: 'Macintosh', maxTouchPoints: 5 }), true)
  assert.equal(isMobile({ userAgent: 'Windows NT', maxTouchPoints: 5 }), false)
  for (const userAgent of ['iPhone', 'iPad', 'iPod']) assert.equal(isAppleMobile({ userAgent }), true)
  assert.equal(isAppleMobile({ userAgent: 'Macintosh', maxTouchPoints: 5 }), true)
  for (const userAgent of ['Android', 'Macintosh', 'Windows NT']) assert.equal(isAppleMobile({ userAgent }), false)
})

test('file sharing requires HTTPS and an actual supported File', () => {
  const file = new File(['image'], 'image.jpg', { type: 'image/jpeg' })
  const navigator = { share() {}, canShare: data => data.files[0] === file }
  assert.equal(canShareFiles(navigator, false, file), false)
  assert.equal(canShareFiles(navigator, true, file), true)
  assert.equal(canShareFiles({ ...navigator, canShare() { throw new Error('unsupported') } }, true, file), false)
})

test('sharing is invoked inside the click activation, cancellation is not a successful save', async () => {
  const file = new File(['video'], 'video.mp4', { type: 'video/mp4' })
  let called = false
  const result = shareFile({ share(data) { called = true; assert.deepEqual(data, { files: [file] }); return Promise.reject(new DOMException('cancel', 'AbortError')) } }, file)
  assert.equal(called, true)
  assert.equal(await result, 'cancelled')
})

test('one share action carries every original image and checks support for the complete batch', async () => {
  const files = [new File(['png'], '1.png', { type: 'image/png' }), new File(['GIF89a'], '2.gif', { type: 'image/gif' })]
  const nav = { canShare(data) { assert.deepEqual(data.files, files); return true },
    share(data) { assert.deepEqual(data.files, files); return Promise.resolve() } }
  assert.equal(canShareFiles(nav, true, files), true)
  assert.equal(canShareFiles(nav, false, files), false)
  assert.equal(canShareFiles(nav, true, []), false)
  assert.equal(await shareFile(nav, files), 'shared')
})

test('an oversize album stops at a complete image and resumes from the first unsent file', async () => {
  const job = { id: 'group', files: ['abcd', 'ef', 'ghi'].map((text, entry) =>
    ({ kind: 'image', mime: 'image/jpeg', entry, name: entry + '.jpg', text })) }
  const images = imageFiles(job)
  for (const includeLength of [true, false]) {
    const fetcher = async url => {
      const { text } = job.files[Number(url.match(/files\/(\d+)/)[1])]
      const headers = { 'Content-Type': 'image/jpeg' }
      if (includeLength) headers['Content-Length'] = String(text.length)
      return new Response(text, { headers })
    }
    const options = { maxBytes: 7, fetcher }
    const first = await loadImageFiles(job, images, options)
    const rest = await loadImageFiles(job, images.slice(first.length), options)
    assert.deepEqual(await Promise.all(first.map(file => file.text())), ['abcd', 'ef'])
    assert.deepEqual(await Promise.all(rest.map(file => file.text())), ['ghi'])
  }
})

test('a failed or empty image never turns into a partial share', async () => {
  const job = { id: 'batch', files: [1, 2].map(entry =>
    ({ kind: 'image', mime: 'image/jpeg', entry, name: entry + '.jpg' })) }
  const fetcher = async url => new Response(url.endsWith('0?inline=1') ? 'jpeg' : '', { headers: { 'Content-Type': 'image/jpeg' } })
  await assert.rejects(loadImageFiles(job, imageFiles(job), { fetcher }), /network/)
})

test('a synchronous share error is handled like a rejected promise', async () => {
  const nav = { share() { throw new DOMException('blocked', 'NotAllowedError') } }
  await assert.rejects(shareFile(nav, [new File(['a'], '1.jpg')]), { name: 'NotAllowedError' })
})

test('batch loading uses original file indexes, excludes videos and prior batches, and preserves GIF bytes', async () => {
  const job = { id: 'test', files: [
    { entry: 1, kind: 'image', name: '1.png', mime: 'image/png' },
    { entry: 3, kind: 'video', name: '3.mp4', mime: 'video/mp4' },
    { entry: 2, kind: 'image', name: '2.gif', mime: 'image/gif' }] }
  const images = imageFiles(job, [2,3])
  assert.deepEqual(images.map(i => i.index), [2])
  assert.equal(imageFileUrl(job, images[0]), './api/jobs/test/files/2')
  const source = new Uint8Array([71,73,70,56,57,97,0,255]), progress = []
  const files = await loadImageFiles(job, images, { progress: (...values) => progress.push(values), fetcher: async (url, options) => {
    assert.equal(url, './api/jobs/test/files/2?inline=1'); assert.equal(options.credentials, 'same-origin')
    return new Response(source, { headers: { 'Content-Type': 'image/gif' } })
  } })
  assert.deepEqual(new Uint8Array(await files[0].arrayBuffer()), source)
  assert.equal(files[0].type, 'image/gif')
  assert.deepEqual(progress, [[1,1]])
})

test('batch loading refuses oversized, failed or non-image responses without silently omitting a file', async () => {
  const job={id:'test'}, images=[{index:0,file:{kind:'image',mime:'image/png',name:'1.png'}}]
  for (const response of [new Response('image', { headers:{'Content-Type':'image/png','Content-Length':'99'} }),
    new Response('image', { headers:{'Content-Type':'image/png'} })]) {
    await assert.rejects(loadImageFiles(job,images,{maxBytes:4,fetcher:async()=>response}), /too_large/)
  }
  for (const response of [new Response('expired',{status:404}), new Response('<html>',{headers:{'Content-Type':'text/html'}})]) {
    await assert.rejects(loadImageFiles(job,images,{fetcher:async()=>response}), /network/)
  }
  const controller = new AbortController();controller.abort()
  await assert.rejects(loadImageFiles(job,images,{signal:controller.signal,fetcher:async()=>new Response('image',{headers:{'Content-Type':'image/png'}})}), {name:'AbortError'})
})

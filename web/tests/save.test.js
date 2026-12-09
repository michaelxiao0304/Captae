import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isMobile, canShareFiles, shareFile } from '../save.js'

test('mobile saving includes iPad desktop mode without treating a touch PC as a phone', () => {
  assert.equal(isMobile({ userAgent: 'iPhone' }), true)
  assert.equal(isMobile({ userAgent: 'Android' }), true)
  assert.equal(isMobile({ userAgent: 'Macintosh', maxTouchPoints: 5 }), true)
  assert.equal(isMobile({ userAgent: 'Windows NT', maxTouchPoints: 5 }), false)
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

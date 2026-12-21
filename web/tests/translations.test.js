import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import en from '../en.js'

test('all browser labels have English translations', () => {
  const app = readdirSync(new URL('../src/', import.meta.url)).filter(file => /\.tsx?$/.test(file))
    .map(file => readFileSync(new URL('../src/' + file, import.meta.url), 'utf8')).join('\n')
  const keys = [...app.matchAll(/\bt\('([^']+)'(?:\)|,)/g)]
  for (const [, key] of keys) assert.ok(en[key], key)
})

test('gallery count and saved-card labels interpolate their values', async context => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  context.after(() => {
    if (original) Object.defineProperty(globalThis, 'navigator', original)
    else delete globalThis.navigator
  })
  Object.defineProperty(globalThis, 'navigator', { configurable: true, value: { language: 'zh-CN' } })
  const { t } = await import('../i18n.js')
  assert.ok(t('下载所选素材（{n}）', { n: 2 }).includes('2'))
  assert.ok(t('{title}，已下载，点击保存', { title: '图片 3' }).includes('图片 3'))
  assert.ok(!t('下载所选素材（{n}）', { n: 2 }).includes('{n}'))
})

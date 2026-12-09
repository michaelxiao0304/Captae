import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import en from '../en.js'

test('all browser labels have English translations', () => {
  const app = ['app.js', 'admin.js'].map(file => readFileSync(new URL('../' + file, import.meta.url), 'utf8')).join('\n')
  const html = ['index.html', 'admin.html'].map(file => readFileSync(new URL('../' + file, import.meta.url), 'utf8')).join('\n')
  const keys = [...app.matchAll(/\bt\('([^']+)'\)/g), ...html.matchAll(/data-(?:i18n|placeholder|aria-label)="([^"]+)"/g)]
  for (const [, key] of keys) assert.ok(en[key], key)
})

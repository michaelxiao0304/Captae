import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import en from '../en.js'

test('all browser labels have English translations', () => {
  const app = readFileSync(new URL('../app.js', import.meta.url), 'utf8')
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8')
  const keys = [...app.matchAll(/\bt\('([^']+)'\)/g), ...html.matchAll(/data-(?:i18n|placeholder|aria-label)="([^"]+)"/g)]
  for (const [, key] of keys) assert.ok(en[key], key)
})

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { createHash } from 'node:crypto'

test('installed Liquid Glass files match the pinned upstream without local edits', () => {
  const manifest = JSON.parse(readFileSync(new URL('../LIQUID-GLASS-SOURCES.json', import.meta.url)))
  const root = new URL('../src/components/liquid-glass/', import.meta.url)
  const files = readdirSync(root, { recursive: true, withFileTypes: true }).filter(file => file.isFile())
  assert.equal(files.length, Object.keys(manifest.files).length)
  for (const [name, hash] of Object.entries(manifest.files))
    assert.equal(createHash('sha256').update(readFileSync(new URL(name, root))).digest('hex'), hash, name)
})

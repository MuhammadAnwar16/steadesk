import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { afterEach, beforeEach, expect, it } from 'vitest'
import { copyLegacySettings } from './migrate'

let root: string
beforeEach(() => (root = mkdtempSync(join(tmpdir(), 'steadesk-migrate-'))))
afterEach(() => rmSync(root, { recursive: true, force: true }))

function seed(folder: string, text: string): void {
  mkdirSync(join(root, folder, 'Local Storage', 'leveldb'), { recursive: true })
  writeFileSync(join(root, folder, 'Local Storage', 'leveldb', '1.log'), text)
}
const read = (folder: string): string =>
  readFileSync(join(root, folder, 'Local Storage', 'leveldb', '1.log'), 'utf8')

it('copies settings once and keeps the old folder', () => {
  seed('medusa-frontend', 'old')
  expect(copyLegacySettings(join(root, 'steadesk'))).toBe(true)
  expect(read('steadesk')).toBe('old')
  expect(read('medusa-frontend')).toBe('old')
  expect(copyLegacySettings(join(root, 'steadesk'))).toBe(false)
})

it('never overwrites existing settings', () => {
  seed('medusa-frontend', 'old')
  seed('steadesk', 'new')
  expect(copyLegacySettings(join(root, 'steadesk'))).toBe(false)
  expect(read('steadesk')).toBe('new')
})

it('does nothing on a fresh install', () => {
  expect(copyLegacySettings(join(root, 'steadesk'))).toBe(false)
  expect(existsSync(join(root, 'steadesk'))).toBe(false)
})

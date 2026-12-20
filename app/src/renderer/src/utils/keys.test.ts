import { expect, it } from 'vitest'
import { keyStatus } from './keys'

const provider = {
  id: 'anthropic',
  label: 'Anthropic',
  key_url: 'https://example.com',
  configured: true,
  ending: 'WXYZ',
  from_environment: false
}

it('says where a key stands without showing it', () => {
  expect(keyStatus(provider)).toBe('Key ending in WXYZ')
  expect(keyStatus({ ...provider, ending: null })).toBe('Key saved')
  expect(keyStatus({ ...provider, configured: false, ending: null })).toBe('No key yet')
  expect(keyStatus({ ...provider, from_environment: true })).toContain('environment')
})

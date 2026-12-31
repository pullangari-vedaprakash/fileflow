import { test } from 'node:test'
import assert from 'node:assert/strict'
import { endpoints } from './src/endpoints.mjs'
test('local loopback socket', () => assert.equal(endpoints().WS_URL, 'ws://localhost:58080'))
test('hosted API and socket', () => assert.deepEqual(endpoints('https://service.invalid/api/'), {
  API_URL: 'https://service.invalid/api', WS_URL: 'wss://service.invalid'
}))
test('reject insecure, credential and signed addresses', () => {
  for (const url of ['http://service.invalid/api', 'https://user@service.invalid', 'https://service.invalid?signature=test']) {
    assert.throws(() => endpoints(url))
  }
})


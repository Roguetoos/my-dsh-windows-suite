/**
 * Smoke test for the suite's components.
 *
 * Runs each component's .ps1 through the same bridge the tools use, then
 * asserts the JSON contract. No DSH host required — run with plain Node:
 *
 *   node test/smoke.mjs
 */
import { strict as assert } from 'node:assert'
import { mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runPowerShell } from '../lib/powershell.js'

const scripts = (name) => fileURLToPath(new URL(`../scripts/${name}`, import.meta.url))
const workdir = mkdtempSync(join(tmpdir(), 'dsh-win-suite-smoke-'))

const checks = []

// --- screenshot -----------------------------------------------------------
{
  const out = join(workdir, 'screenshot.png')
  const result = await runPowerShell(scripts('screenshot.ps1'), ['-Out', out, '-Monitor', '0'])

  assert.equal(typeof result.path, 'string', 'screenshot: path must be a string')
  assert.ok(result.bytes > 0, 'screenshot: file must not be empty')
  assert.ok(result.width > 0 && result.height > 0, 'screenshot: must report pixel size')
  assert.equal(result.monitor, 0, 'screenshot: must echo the monitor index')
  assert.ok(result.screens >= 1, 'screenshot: must report the screen count')

  checks.push({ component: 'screenshot', ok: true, ...result })
}

console.log(JSON.stringify({ ok: true, workdir, checks }, null, 2))

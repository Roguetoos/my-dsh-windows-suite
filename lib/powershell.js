/**
 * Minimal PowerShell bridge for the Windows suite.
 *
 * Every component shells out to powershell.exe with a checked-in .ps1 script
 * and speaks JSON on stdout. No native addon, no build step: a component is a
 * script plus a thin wrapper, so the collection grows without new dependencies.
 */
import { execFile } from 'node:child_process'
import { join } from 'node:path'

const SYSTEM_ROOT = process.env.SystemRoot || process.env.windir || 'C:\\Windows'

/** Pinned interpreter: Windows PowerShell 5.1 ships with every supported Windows. */
export const POWERSHELL = join(SYSTEM_ROOT, 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')

/**
 * Run one .ps1 and parse its stdout as JSON.
 *
 * @param {string} script absolute path of the .ps1
 * @param {string[]} [args] arguments passed through to the script
 * @param {{ timeout?: number }} [options]
 * @returns {Promise<Record<string, unknown>>}
 */
export function runPowerShell(script, args = [], options = {}) {
  const timeout = options.timeout ?? 30000
  return new Promise((resolve, reject) => {
    execFile(
      POWERSHELL,
      ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', script, ...args],
      { windowsHide: true, timeout, maxBuffer: 8 * 1024 * 1024, encoding: 'utf8' },
      (error, stdout, stderr) => {
        if (error) {
          const detail = String(stderr || '').trim() || error.message
          reject(new Error(`powershell failed (${script}): ${detail}`))
          return
        }
        const text = String(stdout || '').trim()
        if (!text) {
          resolve({})
          return
        }
        try {
          resolve(JSON.parse(text))
        } catch {
          // A script that printed something non-JSON still reports instead of throwing.
          resolve({ raw: text })
        }
      },
    )
  })
}

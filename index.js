/**
 * dsh-windows-suite — host half.
 *
 * One bundle, several Windows components. Each component owns one .ps1 under
 * scripts/ and registers one agent tool. `config.components` decides which ones
 * load, so the collection grows without every session paying for all of it.
 *
 * Design rules:
 *  - No native addon and no build step; PowerShell is the execution layer.
 *  - A component that fails to load is skipped, never fatal to the bundle.
 *
 * @module dsh-windows-suite
 */
import { mkdirSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runPowerShell } from './lib/powershell.js'

const HERE = dirname(fileURLToPath(import.meta.url))
const SCRIPTS = join(HERE, 'scripts')

/** Use the host's defineTool when resolvable; a plain object still registers. */
let defineTool = (tool) => tool
try {
  const mod = await import('@deepseek-ai/dsh-tools')
  if (typeof mod?.defineTool === 'function') defineTool = mod.defineTool
} catch {
  // The host owns its own copy of dsh-tools; registration does not depend on it.
}

const prop = (type, required, description) => ({ type, description, ...(required ? { required: true } : {}) })
const objectOutput = {
  schema: { type: 'object', additionalProperties: true },
  render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
}

// --- components -----------------------------------------------------------

const screenshot = {
  id: 'screenshot',
  register(ctx) {
    ctx.tools.register(defineTool({
      name: 'windows_screenshot',
      description: 'Capture a screen on this Windows machine to a PNG and return its absolute path, pixel size and byte size. Does not modify the system. Pass the returned path to an image-reading tool to actually look at the picture.',
      parameters: {
        outPath: prop('string', false, 'Absolute path for the PNG. Defaults to %TEMP%\\dsh-win-suite\\screenshot-<timestamp>.png.'),
        monitor: prop('number', false, 'Monitor index to capture, 0 = primary (default).'),
      },
      output: objectOutput,
      async execute(args = {}) {
        const monitor = Number.isInteger(args.monitor) ? args.monitor : 0
        const out = args.outPath || join(tmpdir(), 'dsh-win-suite', `screenshot-${Date.now()}.png`)
        mkdirSync(dirname(out), { recursive: true })
        const result = await runPowerShell(join(SCRIPTS, 'screenshot.ps1'), ['-Out', out, '-Monitor', String(monitor)])
        return { ok: true, ...result }
      },
    }))
  },
}

const COMPONENTS = [screenshot]

// --- plugin entry ---------------------------------------------------------

export const inject = ['tools']

export function apply(ctx, config = {}) {
  const enabled = Array.isArray(config?.components) && config.components.length > 0
    ? new Set(config.components)
    : null

  for (const component of COMPONENTS) {
    if (enabled && !enabled.has(component.id)) continue
    ctx.effect(() => {
      try {
        component.register(ctx)
      } catch (error) {
        // One broken component must not take the whole collection down.
        console.error(`[dsh-windows-suite] component "${component.id}" failed to load:`, error)
      }
      return () => { /* tools dispose with this plugin fiber */ }
    }, `dsh-windows-suite: ${component.id}`)
  }
}

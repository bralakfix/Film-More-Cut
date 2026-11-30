// Ciclo de vida del servicio Python: puerto libre, token por sesión, arranque, espera y parada.
import { spawn, execFile, type ChildProcess } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { createWriteStream, existsSync, mkdirSync } from 'node:fs'
import { createServer } from 'node:net'
import path from 'node:path'
import { logFailure } from './failureLog'

export interface Backend {
  apiBase: string
  token: string
  stop: () => void
  logPath: string
}

function freePort(): Promise<number> {
  return new Promise((resolve, reject) => {
    const srv = createServer()
    srv.once('error', reject)
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address() as { port: number }
      srv.close(() => resolve(port))
    })
  })
}

async function waitForHealth(apiBase: string, token: string, child: ChildProcess, timeoutMs: number) {
  const deadline = Date.now() + timeoutMs
  while (Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`El servicio terminó al arrancar (código ${child.exitCode}).`)
    try {
      const res = await fetch(`${apiBase}/api/health`, { headers: { 'X-Vedit-Token': token } })
      if (res.ok) return
    } catch {
      /* todavía no escucha */
    }
    await new Promise((r) => setTimeout(r, 250))
  }
  throw new Error(`El servicio no respondió en ${timeoutMs / 1000} s.`)
}

export async function startBackend(root: string, extraEnv: Record<string, string> = {}): Promise<Backend> {
  const port = await freePort()
  const token = randomBytes(24).toString('hex')
  const apiBase = `http://127.0.0.1:${port}`
  // Desarrollo: el entorno virtual del proyecto. Instalado: el Python incluido (`runtime/python`) con sus paquetes.
  const venvPython = path.join(root, '.venv', 'Scripts', 'python.exe')
  const bundled = !existsSync(venvPython)
  const python = bundled ? path.join(root, 'runtime', 'python', 'python.exe') : venvPython
  const tools = path.join(root, 'tools')

  mkdirSync(path.join(root, 'logs'), { recursive: true })
  mkdirSync(path.join(root, 'temp'), { recursive: true })
  const logPath = path.join(root, 'logs', 'desktop-backend.out.log')
  const out = createWriteStream(logPath, { flags: 'a' })

  const child = spawn(python, ['-m', 'vedit_backend', '--port', String(port)], {
    cwd: root,
    windowsHide: true,
    env: {
      ...process.env,
      VEDIT_ROOT: root,
      VEDIT_TOKEN: token,
      ...(bundled
        ? { PYTHONPATH: path.join(root, 'runtime', 'site-packages'), PYTHONNOUSERSITE: '1', VEDIT_ELECTRON_EXE: process.execPath }
        : {}),
      ...extraEnv,
      TEMP: path.join(root, 'temp'),
      TMP: path.join(root, 'temp'),
      PATH: [path.join(tools, 'ffmpeg', 'bin'), path.join(tools, 'git', 'cmd'), process.env.PATH].join(';'),
    },
  })
  child.stdout?.pipe(out)
  child.stderr?.pipe(out)
  let stopping = false
  // Si el servicio se cierra solo con el programa abierto, queda registrado con su código de salida.
  child.on('exit', (code, signal) => {
    if (!stopping && code !== 0 && code !== null) logFailure(root, `El servicio local se cerró solo (código ${code}${signal ? `, señal ${signal}` : ''})`, 'electron.backend_exit', logPath)
  })

  const stop = () => {
    stopping = true
    if (child.exitCode === null && child.pid) {
      // Mata el árbol completo (el backend lanza subprocesos de FFmpeg).
      execFile('taskkill', ['/pid', String(child.pid), '/T', '/F'], () => undefined)
    }
  }

  try {
    await waitForHealth(apiBase, token, child, 30_000)
  } catch (e) {
    stop()
    throw e
  }
  return { apiBase, token, stop, logPath }
}

#!/usr/bin/env node
/**
 * One-command launcher for Anime Tracker.
 *
 *  - Creates .venv (first run) and installs backend/requirements.txt when it changes
 *  - Installs frontend dependencies when package.json/package-lock.json change
 *  - Starts FastAPI (uvicorn) and Vite, waits until both answer, then opens the browser
 *  - Runs the GitHub backup in the background (set AUTO_BACKUP=0 to skip)
 *  - Stops both servers cleanly when you press Ctrl+C
 *
 * Env: API_PORT (8000), WEB_PORT (5173), NO_OPEN (0/1), AUTO_BACKUP (1/0), OLLAMA_URL, TRACKER_DB_PATH
 */

import { spawn, spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import net from 'node:net'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __filename = fileURLToPath(import.meta.url)
const ROOT = path.resolve(path.dirname(__filename), '..')
const BACKEND_DIR = path.join(ROOT, 'backend')
const FRONTEND_DIR = path.join(ROOT, 'frontend')
const VENV_DIR = path.join(ROOT, '.venv')
const IS_WIN = process.platform === 'win32'

function loadDotEnv() {
  const file = path.join(ROOT, '.env')
  if (!existsSync(file)) return
  for (const rawLine of readFileSync(file, 'utf8').split(/\r?\n/)) {
    const line = rawLine.trim()
    if (!line || line.startsWith('#')) continue
    const eq = line.indexOf('=')
    if (eq === -1) continue
    const key = line.slice(0, eq).trim()
    let value = line.slice(eq + 1).trim()
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
      value = value.slice(1, -1)
    }
    if (key && process.env[key] === undefined) process.env[key] = value
  }
}

loadDotEnv()

const API_PORT = String(process.env.API_PORT || '8000')
const WEB_PORT = String(process.env.WEB_PORT || '5173')
const API_URL = `http://127.0.0.1:${API_PORT}`
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`
const NO_OPEN = ['1', 'true', 'yes'].includes(String(process.env.NO_OPEN || '').toLowerCase())
const AUTO_BACKUP = !['0', 'false', 'no'].includes(String(process.env.AUTO_BACKUP || '1').toLowerCase())
const SKIP_BACKUP_ARG = process.argv.includes('--no-backup')

const children = []
let shuttingDown = false

function log(message) {
  console.log(`\x1b[36m[anime-tracker]\x1b[0m ${message}`)
}

function fail(message, error) {
  console.error(`\x1b[31m[anime-tracker]\x1b[0m ${message}`)
  if (error) console.error(error)
  stopAll()
  process.exit(1)
}

function hashFiles(files) {
  const hash = createHash('sha256')
  for (const file of files) {
    hash.update(file)
    hash.update('\0')
    if (existsSync(file)) hash.update(readFileSync(file))
    hash.update('\0')
  }
  return hash.digest('hex')
}

function runSync(command, args, options = {}) {
  const { shell = false, ...rest } = options
  // With shell: true, pass a single command string (Node DEP0190 warns about args + shell).
  const result = shell
    ? spawnSync([command, ...args].join(' '), [], { cwd: ROOT, stdio: 'inherit', shell: true, ...rest })
    : spawnSync(command, args, { cwd: ROOT, stdio: 'inherit', shell: false, ...rest })
  if (result.error) throw result.error
  if (result.status !== 0) {
    throw new Error(`Command failed (${result.status}): ${command} ${args.join(' ')}`)
  }
}

function venvPython() {
  return IS_WIN
    ? path.join(VENV_DIR, 'Scripts', 'python.exe')
    : path.join(VENV_DIR, 'bin', 'python')
}

function findSystemPython() {
  const candidates = IS_WIN
    ? [
        ['python', []],
        ['py', ['-3']],
        ['python3', []],
      ]
    : [
        ['python3', []],
        ['python', []],
      ]
  for (const [command, prefix] of candidates) {
    const probe = spawnSync(command, [...prefix, '--version'], { encoding: 'utf8', shell: false })
    if (probe.status === 0) return { command, prefix }
  }
  return null
}

function ensureVenv() {
  const python = venvPython()
  if (!existsSync(python)) {
    log('First run: creating Python virtual environment (.venv)…')
    const system = findSystemPython()
    if (!system) {
      fail(
        'Python 3.10+ was not found on PATH. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH") and run the start script again.',
      )
    }
    try {
      runSync(system.command, [...system.prefix, '-m', 'venv', VENV_DIR])
    } catch (error) {
      fail('Could not create the Python virtual environment.', error)
    }
  }

  const requirements = path.join(BACKEND_DIR, 'requirements.txt')
  const stampFile = path.join(VENV_DIR, '.requirements.sha256')
  const wanted = hashFiles([requirements])
  const current = existsSync(stampFile) ? readFileSync(stampFile, 'utf8').trim() : ''
  if (wanted !== current) {
    log('Installing Python dependencies…')
    try {
      runSync(python, ['-m', 'pip', 'install', '--disable-pip-version-check', '--quiet', '-r', requirements])
      writeFileSync(stampFile, wanted)
    } catch (error) {
      fail('Could not install backend dependencies from backend/requirements.txt.', error)
    }
  }
  return python
}

function ensureFrontendDeps() {
  const packageJson = path.join(FRONTEND_DIR, 'package.json')
  const packageLock = path.join(FRONTEND_DIR, 'package-lock.json')
  const nodeModules = path.join(FRONTEND_DIR, 'node_modules')
  const stampFile = path.join(FRONTEND_DIR, '.deps.sha256')
  const wanted = hashFiles([packageJson, packageLock])
  const current = existsSync(stampFile) ? readFileSync(stampFile, 'utf8').trim() : ''

  if (!existsSync(nodeModules) || wanted !== current) {
    log('Installing frontend dependencies (npm install)…')
    try {
      runSync('npm', ['install', '--no-audit', '--no-fund'], {
        cwd: FRONTEND_DIR,
        shell: IS_WIN,
      })
      writeFileSync(stampFile, wanted)
    } catch (error) {
      fail('Could not install frontend dependencies. Make sure Node.js 18+ (with npm) is installed.', error)
    }
  }

  const viteBin = path.join(nodeModules, 'vite', 'bin', 'vite.js')
  if (!existsSync(viteBin)) {
    fail('Vite is missing from frontend/node_modules. Delete frontend/node_modules and start again.')
  }
  return viteBin
}

function isPortInUse(port) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host: '127.0.0.1', port: Number(port) })
    const done = (value) => {
      socket.removeAllListeners()
      socket.destroy()
      resolve(value)
    }
    socket.setTimeout(700)
    socket.once('connect', () => done(true))
    socket.once('timeout', () => done(false))
    socket.once('error', () => done(false))
  })
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

async function fetchOk(url) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), 2500)
  try {
    const response = await fetch(url, { signal: controller.signal })
    return response.ok
  } catch {
    return false
  } finally {
    clearTimeout(timer)
  }
}

async function waitForUrl(url, timeoutMs, child, label) {
  const started = Date.now()
  while (Date.now() - started < timeoutMs) {
    if (child && child.exitCode !== null) {
      throw new Error(`${label} exited early with code ${child.exitCode}.`)
    }
    if (await fetchOk(url)) return
    await wait(400)
  }
  throw new Error(`Timed out waiting for ${label} at ${url}.`)
}

function stopChild(child) {
  if (!child || child.exitCode !== null) return
  try {
    if (IS_WIN && child.pid) {
      spawnSync('taskkill', ['/pid', String(child.pid), '/T', '/F'], { stdio: 'ignore' })
    } else {
      child.kill('SIGTERM')
    }
  } catch {
    // process already gone
  }
}

function stopAll() {
  for (const child of children) stopChild(child)
}

function shutdown(code = 0) {
  if (shuttingDown) return
  shuttingDown = true
  log('Shutting down…')
  stopAll()
  process.exit(code)
}

for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP', 'SIGBREAK']) {
  try {
    process.on(signal, () => shutdown(0))
  } catch {
    // signal not supported on this platform
  }
}
process.on('exit', () => stopAll())
process.on('uncaughtException', (error) => fail('Unexpected launcher error.', error))
process.on('unhandledRejection', (error) => fail('Unexpected launcher error.', error))

function openBrowser(url) {
  try {
    if (IS_WIN) {
      spawn('cmd', ['/c', 'start', '', url], { detached: true, stdio: 'ignore', windowsHide: true }).unref()
    } else if (process.platform === 'darwin') {
      spawn('open', [url], { detached: true, stdio: 'ignore' }).unref()
    } else {
      spawn('xdg-open', [url], { detached: true, stdio: 'ignore' }).unref()
    }
  } catch {
    // Opening the browser is a convenience; ignore failures.
  }
}

function startBackup() {
  if (!AUTO_BACKUP || SKIP_BACKUP_ARG) return
  const script = path.join(ROOT, 'scripts', 'github-backup.mjs')
  if (!existsSync(script) || !existsSync(path.join(ROOT, '.git'))) return
  try {
    const child = spawn(process.execPath, [script, '--quiet'], {
      cwd: ROOT,
      stdio: 'ignore',
      detached: false,
      windowsHide: true,
      env: process.env,
    })
    child.on('error', () => {})
    child.unref()
  } catch {
    // Backups must never block or crash the app.
  }
}

async function main() {
  const nodeMajor = Number(process.versions.node.split('.')[0])
  if (nodeMajor < 18) {
    fail(`Node.js 18+ is required (found ${process.versions.node}). Install it from https://nodejs.org and retry.`)
  }

  log(`Project folder: ${ROOT}`)
  const python = ensureVenv()
  const viteBin = ensureFrontendDeps()

  if (await isPortInUse(API_PORT)) {
    fail(
      `Port ${API_PORT} is already in use. Another Anime Tracker instance may be running — open ${WEB_URL} or set API_PORT in .env.`,
    )
  }
  if (await isPortInUse(WEB_PORT)) {
    fail(`Port ${WEB_PORT} is already in use. Close the other app using it or set WEB_PORT in .env.`)
  }

  const sharedEnv = { ...process.env, PYTHONUNBUFFERED: '1', API_PORT, WEB_PORT }

  log(`Starting backend → ${API_URL}`)
  const backend = spawn(
    python,
    ['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', API_PORT],
    { cwd: BACKEND_DIR, env: sharedEnv, stdio: 'inherit' },
  )
  children.push(backend)
  backend.on('error', (error) => fail('Failed to launch the backend process.', error))
  backend.on('exit', (code) => {
    if (!shuttingDown) {
      console.error(`\x1b[31m[anime-tracker]\x1b[0m Backend stopped unexpectedly (code ${code}).`)
      shutdown(1)
    }
  })

  try {
    await waitForUrl(`${API_URL}/api/health`, 60000, backend, 'backend')
  } catch (error) {
    fail('The backend did not start. Check the log above for details.', error)
  }

  log(`Starting frontend → ${WEB_URL}`)
  const frontend = spawn(process.execPath, [viteBin], {
    cwd: FRONTEND_DIR,
    env: sharedEnv,
    stdio: 'inherit',
  })
  children.push(frontend)
  frontend.on('error', (error) => fail('Failed to launch the frontend dev server.', error))
  frontend.on('exit', (code) => {
    if (!shuttingDown) {
      console.error(`\x1b[31m[anime-tracker]\x1b[0m Frontend stopped unexpectedly (code ${code}).`)
      shutdown(1)
    }
  })

  try {
    await waitForUrl(WEB_URL, 60000, frontend, 'frontend')
  } catch (error) {
    fail('The frontend dev server did not start. Check the log above for details.', error)
  }

  console.log('')
  log(`Anime Tracker is ready: \x1b[1m${WEB_URL}\x1b[0m`)
  log('Keep this window open while you use the app. Press Ctrl+C here to stop both servers.')
  if (process.env.OLLAMA_URL) log(`Ollama endpoint: ${process.env.OLLAMA_URL}`)
  console.log('')

  if (!NO_OPEN) openBrowser(WEB_URL)
  else log('NO_OPEN is set — open the URL above in your browser.')

  startBackup()
}

main().catch((error) => fail('Startup failed.', error))

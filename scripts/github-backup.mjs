#!/usr/bin/env node
/**
 * Automatic GitHub backup for Anime Tracker.
 *
 * Commits every tracked change in the project folder and pushes it to origin.
 * Only project files are backed up — tracker.db, .env, .venv, node_modules and
 * other local/private files are excluded by .gitignore.
 *
 * Run directly (`node scripts/github-backup.mjs`), via backup.bat / backup.sh,
 * or automatically in the background whenever the app starts (`start.bat`).
 *
 * Flags:
 *   --quiet    Only print problems (used by the start script)
 *   --strict   Exit with a non-zero code when commit/push fails
 */

import { spawnSync } from 'node:child_process'
import { closeSync, existsSync, openSync, rmSync, statSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
const QUIET = process.argv.includes('--quiet')
const STRICT = process.argv.includes('--strict')
const LOCK_FILE = path.join(ROOT, '.git', 'anime-tracker-backup.lock')

function log(message) {
  if (!QUIET) console.log(`[github-backup] ${message}`)
}

function warn(message) {
  console.error(`[github-backup] ${message}`)
}

function finish(code) {
  try {
    rmSync(LOCK_FILE, { force: true })
  } catch {
    // ignore
  }
  process.exit(code)
}

function git(args, { capture = true } = {}) {
  const result = spawnSync('git', args, {
    cwd: ROOT,
    encoding: 'utf8',
    stdio: capture ? ['ignore', 'pipe', 'pipe'] : ['ignore', 'inherit', 'inherit'],
    windowsHide: true,
    env: { ...process.env, GIT_TERMINAL_PROMPT: '0', GIT_ASKPASS: 'echo' },
  })
  return {
    ok: result.status === 0,
    status: result.status,
    stdout: (result.stdout || '').trim(),
    stderr: (result.stderr || '').trim(),
    error: result.error,
  }
}

function redact(url) {
  return String(url || '').replace(/\/\/[^/@]+@/, '//***@')
}

function timestamp() {
  const now = new Date()
  const pad = (value) => String(value).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())} ${pad(now.getHours())}:${pad(now.getMinutes())}`
}

function main() {
  // 1. Is this a git repository with a remote?
  if (!existsSync(path.join(ROOT, '.git'))) {
    log('No .git folder found — nothing to back up. Create the repository first (see README).')
    return finish(STRICT ? 1 : 0)
  }

  let lockFd = null
  try {
    lockFd = openSync(LOCK_FILE, 'wx')
  } catch {
    // A previous backup may have crashed while holding the lock; expire it after 5 minutes.
    try {
      const ageMs = Date.now() - statSync(LOCK_FILE).mtimeMs
      if (ageMs > 5 * 60 * 1000) {
        rmSync(LOCK_FILE, { force: true })
        lockFd = openSync(LOCK_FILE, 'wx')
      }
    } catch {
      lockFd = null
    }
    if (lockFd === null) {
      log('Another backup is already running — skipping this one.')
      return finish(0)
    }
  }
  closeSync(lockFd)
  try {
    const gitVersion = git(['--version'])
    if (!gitVersion.ok) {
      throw new Error('git is not installed or not on PATH.')
    }

    const remote = git(['remote', 'get-url', 'origin'])
    if (!remote.ok || !remote.stdout) {
      warn('No "origin" remote is configured — cannot push to GitHub.')
      return finish(STRICT ? 1 : 0)
    }

    const branchResult = git(['rev-parse', '--abbrev-ref', 'HEAD'])
    const branch = branchResult.ok ? branchResult.stdout : 'main'

    // 2. Stage + commit any changes (respects .gitignore, so no DB/secrets).
    const add = git(['add', '-A'])
    if (!add.ok) {
      throw new Error(`git add failed: ${add.stderr || add.stdout || 'unknown error'}`)
    }

    const staged = git(['diff', '--cached', '--quiet'])
    const hasChanges = !staged.ok
    let committed = false
    if (hasChanges) {
      // Make sure a commit identity exists; fall back to a neutral local identity.
      const name = git(['config', 'user.name'])
      const email = git(['config', 'user.email'])
      const identityArgs = []
      if (!name.ok || !name.stdout) identityArgs.push('-c', 'user.name=Anime Tracker')
      if (!email.ok || !email.stdout) identityArgs.push('-c', 'user.email=anime-tracker@localhost')
      const commit = git([...identityArgs, 'commit', '-m', `Backup: ${timestamp()}`])
      if (!commit.ok) {
        throw new Error(`git commit failed: ${commit.stderr || commit.stdout || 'unknown error'}`)
      }
      committed = true
      if (!QUIET) {
        const changed = git(['diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD'])
        const files = changed.ok && changed.stdout ? changed.stdout.split(/\r?\n/).filter(Boolean) : []
        log(
          `Committed ${files.length} file${files.length === 1 ? '' : 's'}: ${files.slice(0, 6).join(', ')}${files.length > 6 ? ', …' : ''}`,
        )
      }
    }

    // 3. Push to the remote (also pushes commits made manually since the last backup).
    const upstream = git(['rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{u}'])
    const pushArgs = upstream.ok && upstream.stdout ? ['push', '--quiet'] : ['push', '--quiet', '-u', 'origin', branch]
    const push = git(pushArgs)
    if (!push.ok) {
      const detail = (push.stderr || push.stdout || '').split(/\r?\n/).filter(Boolean).slice(-3).join(' | ')
      throw new Error(`git push failed${detail ? `: ${detail}` : ''}`)
    }

    if (committed) {
      log(`Pushed backup to ${redact(remote.stdout)} (${branch}).`)
    } else {
      log(`Already up to date — nothing new to back up to ${redact(remote.stdout)} (${branch}).`)
    }
    return finish(0)
  } catch (error) {
    warn(`Backup failed: ${error.message}`)
    warn('Your local files are safe. Run backup.bat / backup.sh later to retry, or check `git status` / your GitHub login.')
    return finish(STRICT ? 1 : 0)
  }
}

main()

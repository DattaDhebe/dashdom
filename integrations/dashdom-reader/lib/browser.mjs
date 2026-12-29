import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { access, constants, lstat, mkdir, mkdtemp, readFile, realpath, rename, rm, unlink, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, isAbsolute, join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { promisify } from 'node:util'

const version = '1.2.1'
// Release target, SHA-256 of the archive, SHA-256 of its unmodified executable.
const builds = {
  'win32-x64': ['x86_64-pc-windows-msvc',
    '09bc929007d582e9e35b08822772155001525980c7e4fbe8aeb60ad86bfcca8b',
    '19f3838eab93257d65eb6350906a8d8a72f211bd29624c6a9fc9d40772bdebd4'],
  'linux-x64': ['x86_64-unknown-linux-gnu',
    '6926486da80b18934cff471a67cdbcea3d1bb9da098f78d49de38b78b6e7ffa3',
    '9135134c336d30c748c3c6dbd6403f73870185cf18f50d2734e6fd081da27281'],
  'linux-arm64': ['aarch64-unknown-linux-gnu',
    'fb28b3e1357f74a9975ba1f40ef56d368a9019ea3585bf9988c4b3a8fcc87345',
    '5e3652b0926ba976bc4dce8aac5952a3506481431eb433bb5e74775ea2b1e9f6'],
  'darwin-x64': ['x86_64-apple-darwin',
    'f8a48d5017749b7efd2f50b9d2da3e371033964dad3b22cec302997e0d031e4d',
    'b57e722e6c1b0bf343f7d25a35729272effc41caab90d903cd4bc8a750aa5d1a'],
  'darwin-arm64': ['aarch64-apple-darwin',
    'edeab50d3af4ef520e8b5fb7f5c8c615040c37ccf4ac7567a7e70c7f800d2f6e',
    'e6673ac497b605ab02c2909acef16e5934acca2e30de9ccea36adb481a788149']
}
const platform = `${process.platform}-${process.arch}`
const windows = process.platform === 'win32'
const executable = windows ? 'dashdom.exe' : 'dashdom'
const sha256 = data => createHash('sha256').update(data).digest('hex')
const pending = new Map()

function cacheRoot() {
  if (process.platform === 'darwin') return join(homedir(), 'Library', 'Caches')
  const configured = windows ? process.env.LOCALAPPDATA : process.env.XDG_CACHE_HOME
  if (configured && isAbsolute(configured)) return configured
  return windows ? join(homedir(), 'AppData', 'Local') : join(homedir(), '.cache')
}

async function verified(file, signal) {
  const info = await lstat(file)
  if (!info.isFile() || info.size > 16 * 1024 * 1024) return false
  await access(file, constants.X_OK)
  return sha256(await readFile(file, { signal })) === builds[platform][2]
}

async function download(signal) {
  const [target, digest] = builds[platform]
  const archive = `dashdom-${version}-${target}.${windows ? 'zip' : 'tar.gz'}`
  const url = `https://github.com/DattaDhebe/dashdom/releases/download/v${version}/${archive}`
  const response = await fetch(url, { signal })
  if (!response.ok || !response.body) {
    await response.body?.cancel()
    throw new Error(`DashDOM download failed (HTTP ${response.status})`)
  }
  const chunks = []
  let bytes = 0
  for await (const chunk of response.body) {
    bytes += chunk.length
    if (bytes > 5 * 1024 * 1024) throw new Error('DashDOM archive exceeds 5 MiB')
    chunks.push(chunk)
  }
  const data = Buffer.concat(chunks)
  if (sha256(data) !== digest) throw new Error('DashDOM archive SHA-256 mismatch')
  return data
}

// Windows can hold a new executable briefly after tar exits. Only retry
// publication of the verified directory. Never repeat the download or page read.
export async function publishBrowser(temp, destination, signal, move = rename) {
  const file = join(destination, executable)
  for (let attempt = 0; ; attempt++) {
    signal.throwIfAborted()
    try {
      await move(temp, destination)
      return
    } catch (error) {
      // A concurrent installer may already have published a complete copy.
      if (await verified(file, signal).catch(() => false)) return
      signal.throwIfAborted()
      if (!['EPERM', 'EACCES', 'EBUSY'].includes(error.code)) throw error
      if (attempt === 6) {
        throw new Error('Could not cache the verified browser. Check that the DashDOM Reader cache is writable and retry.')
      }
      await delay(40 * 2 ** attempt, undefined, { signal })
    }
  }
}

async function findOrInstall(root, destination, signal) {
  // Do not run a version probe or accept arbitrary binaries or command shims.
  for (const dir of (process.env.PATH || '').split(delimiter)) {
    if (!isAbsolute(dir)) continue
    signal.throwIfAborted()
    const candidate = await realpath(join(dir, executable)).catch(() => null)
    if (candidate && await verified(candidate, signal).catch(() => false)) return candidate
  }
  const data = await download(signal)
  await mkdir(root, { recursive: true, mode: 0o700 })
  const temp = await mkdtemp(join(root, '.install-'))
  try {
    const archive = join(temp, 'download')
    await writeFile(archive, data, { signal, flag: 'wx', mode: 0o600 })
    const tar = windows ? join(process.env.SystemRoot || 'C:\\Windows', 'System32', 'tar.exe') : '/usr/bin/tar'
    const env = windows ? { SystemRoot: process.env.SystemRoot } : { PATH: '/usr/bin:/bin' }
    await promisify(execFile)(tar, ['-xf', 'download', executable, 'LICENSE', 'THIRD-PARTY-NOTICES.txt'],
      { cwd: temp, env, signal, windowsHide: true })
    await unlink(archive)
    if (!await verified(join(temp, executable), signal)) throw new Error('DashDOM executable SHA-256 mismatch')
    await publishBrowser(temp, destination, signal)
    return join(destination, executable)
  } finally {
    await rm(temp, { recursive: true, force: true, maxRetries: 3 })
  }
}

export async function resolveBrowser({ signal = AbortSignal.timeout(60_000) } = {}) {
  signal.throwIfAborted()
  if (!builds[platform]) throw new Error(`No DashDOM ${version} release for ${platform}`)
  const root = join(cacheRoot(), 'dashdom-reader')
  const destination = join(root, `${version}-${platform}`)
  const file = join(destination, executable)
  try {
    if (await verified(file, signal)) return file
    throw new Error(`DashDOM cache SHA-256 mismatch. Remove ${destination} and retry.`)
  } catch (error) {
    if (error.code !== 'ENOENT') throw error
  }

  // Share one cold start. Cancelling one read must not cancel another's download.
  signal.throwIfAborted()
  let job = pending.get(destination)
  if (!job) {
    const controller = new AbortController()
    job = { controller, readers: 0, ready: findOrInstall(root, destination, controller.signal) }
    pending.set(destination, job)
  }
  job.readers++
  let cancel
  const cancelled = new Promise((_, reject) => {
    cancel = () => reject(signal.reason)
    signal.addEventListener('abort', cancel, { once: true })
  })
  try {
    return await Promise.race([job.ready, cancelled])
  } finally {
    signal.removeEventListener('abort', cancel)
    if (--job.readers === 0) {
      pending.delete(destination)
      job.controller.abort()
    }
  }
}

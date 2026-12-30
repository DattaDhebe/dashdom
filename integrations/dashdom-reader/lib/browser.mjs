import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { access, constants, lstat, mkdir, mkdtemp, readFile, realpath, rename, rm, unlink, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, isAbsolute, join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { promisify } from 'node:util'

const version = '1.8.0'
// Release target, SHA-256 of the archive, SHA-256 of its unmodified executable.
const builds = {
  'win32-x64': ['x86_64-pc-windows-msvc',
    '7a20fbea8e4fdbe4e58c64fd20e9bf2061f888297f307dea7a0f05f446920811',
    '27d1a19e805f239f2dd1c5dbe2ab9aba6da1ec173d5bf91ef884da72d184925c'],
  'linux-x64': ['x86_64-unknown-linux-gnu',
    'f423bab7a55c31cee20c2da90f542968a7d4e9cba62a1a451b25d277e96466fe',
    '2b7f44a88abfefc235c2fa756a99fab8f3390522ce6eb8e71a5379c28330e2d5'],
  'linux-arm64': ['aarch64-unknown-linux-gnu',
    'bee639ad80aed3851aa0f8fd6c49e64bb1026f77b80f2c0a7161fd4f89850c15',
    '9ba6ebe8be3ac3db82d58e49b0209d337a1d53ebd44366aeee52484a04cba745'],
  'darwin-x64': ['x86_64-apple-darwin',
    'eb117a0b6737006d35b603508226e6f64f606e6ff228a6fc3cebd8fb0d1e5add',
    'c2425259a7e71ae9498517b485f809fe677fba528837b64535eee5b2ba38ac31'],
  'darwin-arm64': ['aarch64-apple-darwin',
    '5e5a7f1b3a03faf839276be02216dceb3386f3beaa7c6230fb509bc035917a08',
    'f5921ae13fce80d4da4c64e13fad40f3a30c18603f08a6ed64ee84b097215f76']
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

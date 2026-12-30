import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { access, constants, lstat, mkdir, mkdtemp, readFile, realpath, rename, rm, unlink, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, isAbsolute, join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { promisify } from 'node:util'

const version = '1.9.0'
// Release target, SHA-256 of the archive, SHA-256 of its unmodified executable.
const builds = {
  'win32-x64': ['x86_64-pc-windows-msvc',
    'e6dcdfcca1a466784ec71e24b2f4d131d3aa7a5d67a2699369bcae38b121d56a',
    'c52e0ae5be763a285d590e04cd5db4ab33ffe7a8d890a1c7307f8d4d45a48270'],
  'linux-x64': ['x86_64-unknown-linux-gnu',
    '41dba7f6324c79b6d6900c8b01592acefdb56b30ebd6f8279f0edd7128df0cae',
    '5e700bd1b7d35eec3a3fa740ab6f5c41007428eb95fbc6f1fb67d0e68df249bf'],
  'linux-arm64': ['aarch64-unknown-linux-gnu',
    '45ad463d0e50f4d7cd16395724ebf5c77f71aa000f60603dcf6b6e5e433ac613',
    '5a4ab2cffc4c2a1622b238ecf012a321d633ad4598b9a4d015b7bb3626d94ea0'],
  'darwin-x64': ['x86_64-apple-darwin',
    '3447493a60510a811dba70e321e7195d0906c4c033331fba528d629b27430520',
    'c88b99fc557c5bf8a8c4d14d18d5365dc029ccd6dda6c9bb4e5824c25ac9eeae'],
  'darwin-arm64': ['aarch64-apple-darwin',
    '194fb163edf0cb0b0094c1ebe4973ef98587e25d82b7b2aa7be48a97939f5999',
    '1b6d13b1683603d277f0d5a91efbda2fb54b3a88c555fdc0f34540ca15d3ad85']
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

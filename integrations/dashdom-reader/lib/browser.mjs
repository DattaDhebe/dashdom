import { execFile } from 'node:child_process'
import { createHash } from 'node:crypto'
import { access, constants, lstat, mkdir, mkdtemp, readFile, realpath, rename, rm, unlink, writeFile } from 'node:fs/promises'
import { homedir } from 'node:os'
import { delimiter, isAbsolute, join } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'
import { promisify } from 'node:util'

const version = '1.1.0'
// Release target, SHA-256 of the archive, SHA-256 of its unmodified executable.
const builds = {
  'win32-x64': ['x86_64-pc-windows-msvc',
    'c16712188f6f840501d2c914163be119d27f95d88dedb20d4639942ff98feee9',
    'abf4d8bba9b917534e9f284fde9769b8666946fd7902aa06c667bf9b19cd2003'],
  'linux-x64': ['x86_64-unknown-linux-gnu',
    '883ff6edb14e3d3748179abfd2a8b9bfaac9b0b6cbb085ae49ee74777d6ddd09',
    'ede028e9215e94e6dac16fc1cad12dbc48417a8c2e184b27432f117bc3fe23e3'],
  'linux-arm64': ['aarch64-unknown-linux-gnu',
    'd74800a1201090bc2ffbd35717b4f8eef01b6005c03dfacd482d7f94f0769cf7',
    '12c29ac3132187d5a7134694366c70d27ec6a1224a2bb8b44eee645959430476'],
  'darwin-x64': ['x86_64-apple-darwin',
    'e2767072b720ae09fdbfa16417b92d434bc8d55d7948752181dcacad86fa72d0',
    'd68c7bbfde3f97643d4155283e9a047e6f3bf1f6241cb555a493a504844aabee'],
  'darwin-arm64': ['aarch64-apple-darwin',
    'f985fd8408f09c6508da806d0f11fb5ba6fa08516b6cab5df436e32ea2ae998f',
    'bceb2bc3470fb623ff011649d01169beb91911892888124d292ce78a0a471280']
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

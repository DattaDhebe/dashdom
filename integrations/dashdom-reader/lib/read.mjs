import { createInterface } from 'node:readline';

export const tool = {
  name: 'dashdom_read',
  description: 'Open a public HTTP(S) page in an isolated, read-only browser and fetch its URL, HTTP status, title, body text, headings and links. Supply a CSS selector for specific content. No login, cookies from a user profile, JavaScript, clicks or form submissions.',
  inputSchema: {
    type: 'object',
    properties: {
      url: { type: 'string', description: 'Absolute public HTTP(S) URL without credentials.', maxLength: 8192 },
      selector: { type: 'string', description: 'Optional CSS selector for up to 20 additional matches.', minLength: 1, maxLength: 1024 },
      language: { type: 'string', description: 'Optional language tag for the request, e.g. en or ja-JP.', maxLength: 64 },
    },
    required: ['url'],
    additionalProperties: false,
  },
  annotations: {
    title: 'Read a public web page',
    readOnlyHint: true,
    destructiveHint: false,
    idempotentHint: true,
    openWorldHint: true,
  },
};

// Keep credentials out of this public-only interface. The native browser also
// checks every destination, resolved address and redirect under its normal policy.
export function validate(args) {
  if (!args || typeof args !== 'object' || Array.isArray(args) ||
      Object.keys(args).some(key => !Object.hasOwn(tool.inputSchema.properties, key))) {
    return 'Supply only url, selector and language.';
  }
  if (typeof args.url !== 'string' || args.url.length > 8192 || !/^https?:\/\//i.test(args.url)) {
    return 'Provide an absolute public HTTP(S) URL.';
  }
  let url;
  try { url = new URL(args.url); } catch { return 'Invalid URL.'; }
  const sensitive = /(?:^|[-_.\[\]])(?:apikey|auth|authorization|code|key|password|pass|passwd|secret|session|signature|sig|token|csrf|otp|accesskey|accesstoken|refreshtoken)(?:$|[-_.\[\]])/i;
  if (url.username || url.password || [...url.searchParams.keys()].some(key => sensitive.test(key))) {
    return 'Use a public URL without credentials or signed parameters.';
  }
  if (args.selector !== undefined && (typeof args.selector !== 'string' ||
      !args.selector.trim() || Buffer.byteLength(args.selector) > 1024)) {
    return 'Use a CSS selector of 1 to 1024 bytes.';
  }
  if (args.language !== undefined && (typeof args.language !== 'string' ||
      args.language.length > 64 || !/^[a-z]+(?:-[a-z0-9]+)*$/i.test(args.language))) {
    return 'Use a language tag such as en or ja-JP.';
  }
}

// A fresh native process owns exactly one page. The outer client cannot choose
// a native method, change network policy, run scripts or reuse a previous tab.
export async function readPage(open, args, signal) {
  const browser = await open(signal);
  const lines = createInterface({ input: browser.stdout, crlfDelay: Infinity });
  const output = lines[Symbol.asyncIterator]();
  const stop = () => {
    lines.close();
    browser.stdin.destroy();
    if (browser.exitCode === null && !browser.killed) browser.kill();
  };
  signal.addEventListener('abort', stop, { once: true });
  browser.once('error', () => lines.close());
  browser.stdin.on('error', () => lines.close());
  let id = 0;
  function send(message) {
    signal.throwIfAborted();
    browser.stdin.write(JSON.stringify({ jsonrpc: '2.0', ...message }) + '\n');
  }
  async function request(method, params) {
    send({ id: ++id, method, params });
    for (;;) {
      const { value, done } = await output.next();
      if (done) throw new Error('The browser stopped before returning a result.');
      const reply = JSON.parse(value);
      if (reply.id !== id) continue;
      if (reply.error || reply.result?.isError) {
        const message = reply.error?.message ?? reply.result?.content?.[0]?.text ?? '';
        const status = /server returned HTTP (\d{3})\b/.exec(message);
        if (status) throw new Error(`The page returned HTTP ${status[1]}.`);
        throw new Error(method === 'initialize' ? 'Browser initialization failed.' :
          params.name === 'dashdom_extract' ? 'Unable to extract content. Check the CSS selector.' :
          'Could not read this page. Check the public URL, network access and language.');
      }
      return reply.result;
    }
  }
  async function call(name, input) {
    const result = await request('tools/call', { name, arguments: input });
    return result.structuredContent;
  }
  try {
    await request('initialize', {
      protocolVersion: '2025-11-25', capabilities: {},
      clientInfo: { name: 'dashdom-reader', version: '0.1.0' },
    });
    send({ method: 'notifications/initialized' });
    const target = new URL(args.url);
    target.hash = '';
    const page = await call('dashdom_navigate', {
      url: target.href, javascript: false, language: args.language,
    });
    const { url, status, title, text, lang, dir } = page;
    const limited = [];
    if ([...text].length >= 4000) limited.push('text');
    if ([...title].length >= 512) limited.push('title');

    // Reuse the already parsed DOM for all details. Never navigate twice.
    async function extract(key, selector, limit) {
      const { elements } = await call('dashdom_extract', { selector, limit: limit + 1 });
      if (elements.length > limit || elements.some(e => [...e.text].length >= 1000)) limited.push(key);
      return elements.slice(0, limit).map(({ tag, text, href }) => ({ tag, text, href }));
    }
    const headings = await extract('headings', 'h1,h2,h3', 12);
    const links = await extract('links', 'a[href]', 20);
    const matches = args.selector ? await extract('matches', args.selector, 20) : undefined;
    return { url, status, title, text, lang, dir, headings, links, matches, limited };
  } finally {
    signal.removeEventListener('abort', stop);
    stop();
  }
}

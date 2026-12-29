import { createInterface } from 'node:readline';

export const readerVersion = '1.1.0';

export const tool = {
  name: 'dashdom_read',
  description: 'Read a public HTTP(S) page, find a phrase, or request article blocks or table rows. Each call loads a fresh document. No login, profile cookies, JavaScript, clicks or form submissions.',
  inputSchema: {
    type: 'object',
    properties: {
      url: { type: 'string', description: 'Absolute public HTTP(S) URL without credentials.', maxLength: 8192 },
      format: { type: 'string', enum: ['page', 'article', 'table'], default: 'page', description: 'Use page for text, search or CSS, article for blocks with source links, or table for labeled rows.' },
      index: { type: 'integer', minimum: 0, maximum: Number.MAX_SAFE_INTEGER, description: 'Table format only. Zero-based table index, starting at 0.' },
      selector: { type: 'string', description: 'Optional CSS selector for up to 20 additional matches.', minLength: 1, maxLength: 1024 },
      language: { type: 'string', description: 'Optional language tag for the request, e.g. en or ja-JP.', maxLength: 64 },
      query: { type: 'string', description: 'Find the first case-sensitive literal phrase at or after offset and return surrounding text. Whitespace is normalized. Up to 1024 UTF-8 bytes.', minLength: 1, maxLength: 1024 },
      offset: { type: 'integer', description: 'Zero-based character, article block or data row. For more results use next_offset with the same URL and options.', minimum: 0, maximum: Number.MAX_SAFE_INTEGER, default: 0 },
      limit: { type: 'integer', description: 'Page characters (1–4000, default 4000) or article blocks/table rows (1–20, default 10).', minimum: 1, maximum: 4000 },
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
    return 'Supply only url, format, index, selector, language, query, offset and limit.';
  }
  const format = args.format === undefined ? 'page' : args.format;
  if (!tool.inputSchema.properties.format.enum.includes(format)) return 'Use page, article or table format.';
  if (args.index !== undefined && (format !== 'table' || !Number.isSafeInteger(args.index) || args.index < 0)) {
    return 'Supply a nonnegative index only for table format.';
  }
  if (format !== 'page' && (args.query !== undefined || args.selector !== undefined)) {
    return 'Use page format for a text query or CSS selector.';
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
  if (args.offset !== undefined && (!Number.isSafeInteger(args.offset) || args.offset < 0)) {
    return 'Use a nonnegative safe integer for offset.';
  }
  const maximum = format === 'page' ? 4000 : 20;
  if (args.limit !== undefined && (!Number.isInteger(args.limit) || args.limit < 1 || args.limit > maximum)) {
    return `Use a limit between 1 and ${maximum} for ${format} format.`;
  }
  if (args.query !== undefined) {
    if (typeof args.query !== 'string' || Buffer.byteLength(args.query) > 1024) {
      return 'Use a literal query of up to 1024 UTF-8 bytes.';
    }
    // Match the native split_whitespace and Unicode scalar count before fetching.
    const phrase = args.query.split(/\p{White_Space}+/u).filter(Boolean).join(' ');
    if (!phrase) return 'The query must not be empty.';
    if ([...phrase].length > (args.limit ?? 4000)) return 'The query is longer than the text limit.';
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
        if (params.name === 'dashdom_article' || params.name === 'dashdom_table') {
          if (message.includes('no matching table')) throw new Error('No visible HTML table at this index.');
          if (message.includes('offset exceeds total')) throw new Error('The offset exceeds the available content. Restart at offset 0.');
          throw new Error('Unable to read this structure. Try page format for plain text.');
        }
        if (params.name === 'dashdom_text') {
          throw new Error(message.includes('text offset exceeds total')
            ? 'The offset exceeds the current page length. Restart at offset 0.'
            : 'Could not read the requested text. Check the query, offset and limit.');
        }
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
      clientInfo: { name: 'dashdom-reader', version: readerVersion },
    });
    send({ method: 'notifications/initialized' });
    const target = new URL(args.url);
    target.hash = '';
    const page = await call('dashdom_navigate', {
      url: target.href, javascript: false, language: args.language,
    });
    const { url, status, title, lang, dir } = page;
    if (args.format === 'article' || args.format === 'table') {
      const isTable = args.format === 'table';
      const result = await call(isTable ? 'dashdom_table' : 'dashdom_article', {
        index: args.index, offset: args.offset, limit: args.limit, revision: page.revision,
      });
      // A revision has meaning only in the tab that is about to close.
      const { revision, ...content } = result;
      if (revision !== page.revision) throw new Error('The document changed while it was being read.');
      const limited = [];
      if (content.next_offset !== null) limited.push(isTable ? 'rows' : 'blocks');
      if (isTable ? content.truncated : content.blocks.some(block => block.truncated)) limited.push('content');
      if ([...title].length >= 512) limited.push('title');
      return { ...content, status, title, lang, dir, format: args.format, limited };
    }
    // The revision belongs only to this fresh navigation. A later read loads
    // the URL again, including when it starts at a previous next_offset.
    const { text, offset, total, next_offset, match_offset } = await call('dashdom_text', {
      query: args.query, offset: args.offset, limit: args.limit, revision: page.revision,
    });
    const limited = [];
    if (next_offset !== null) limited.push('text');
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
    return { url, status, title, text, offset, total, next_offset, match_offset,
      lang, dir, headings, links, matches, limited };
  } finally {
    signal.removeEventListener('abort', stop);
    stop();
  }
}

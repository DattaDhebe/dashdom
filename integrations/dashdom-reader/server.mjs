// Loading a client or listing tools never fetches or runs the browser.
import { spawn } from 'node:child_process';
import { resolveBrowser } from './lib/browser.mjs';
import { serve } from './lib/stdio.mjs';

await serve(async signal => {
  const executable = await resolveBrowser({ signal });
  signal.throwIfAborted();
  return spawn(executable, ['mcp'], { windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'] });
});

# Restore selected tab preferences

DashDOM starts with no persistent browser state. A trusted operator can
choose one HTTP(S) origin and specific non-sensitive Web Storage keys at
process startup. This works with the CLI and MCP. A page or an MCP tool
call cannot choose files or add keys. No profile is available to a crawl.

```sh
dashdom --profile-dir ./my-reading-prefs --profile-origin https://example.org --persist-key theme --persist-key language mcp
```

Start a later process with the same directory, origin and keys. Reuse the
same `session_id` and navigate normally. The website sees the saved
`theme` and `language` values in their original `localStorage` and
`sessionStorage` areas before its first script runs. Other origins and
other tab names see independent stores. Ports and schemes matter. The CLI
`navigate` command uses the tab named `default`.

For Python, use the [client](../integrations/clients/) as follows.

```python
with DashDOM(binary, profile_dir="my-reading-prefs",
             profile_origin="https://example.org", persist_keys=["theme", "language"]) as browser:
    page = browser.tab("reading").read("https://example.org/", idle_ms=150)
```

Node.js accepts the same options in camel case.

```js
const browser = await DashDOM.open(binary, {
  profileDir: "my-reading-prefs", profileOrigin: "https://example.org",
  persistKeys: ["theme", "language"]
});
try {
  const page = await browser.tab("reading").read("https://example.org/", {idle_ms: 150});
  console.log(page.title);
} finally {
  await browser.close();
}
```

## Data lifetime

- Successful MCP operations checkpoint the selected keys. A successful CLI
  navigation saves after its requested wait. Wait for asynchronous updates
  before exiting. A later timer alone cannot trigger a disk write.
- Closing a page keeps the preferences. `dashdom_close_session` or
  `tab.close()` forgets that tab, including its saved preferences. Closing
  the whole client preserves the last checkpoint.
- Opening the directory never sends a request. For automatic URL reopening,
  use the independent [URL profile](../integrations/clients/#save-url-profiles-explicitly)
  in addition to these settings. Browser history, credentials, cookies,
  the live DOM, form controls and unselected keys are outside the format.
- The directory contains a lock and a **plaintext** state file. Do not
  select keys that may contain private data, tokens or login information.
  A site can write any value to an allowed key. Use a separate directory
  per operator. Keep it out of version control. Use a private parent on
  Windows. On Unix an existing directory must be private (mode 0700).
- Only one DashDOM process can open the directory. Changing origin or the
  key set requires a separate directory. To reset everything, close the
  process and remove the dedicated directory. Start in a new directory
  when recovering from an invalid file.
- Limits are 32 tabs, 16 keys, 128 ASCII letters, digits, hyphens, dots
  or underscores per name, 4 KiB per value, and 1 MiB total. Writes use
  a temporary file and replacement. Failed saves preserve the prior file.
  A form action may already have completed when a save fails. Inspect
  the live page before deciding whether to act again.

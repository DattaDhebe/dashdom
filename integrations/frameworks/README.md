# Read pages from agent frameworks

For a JavaScript-updated value, try the [Hermes Agent and LangChain
scripted extractor](SCRIPTED.md). The [agent-browser evaluation](AGENT_BROWSER.md)
uses the separate development CDP bridge. Both include local replay commands.

## Static reads

These examples use the [one-page SDK](../clients/#one-page-reads).
Use a trusted local package and copy the adapter beside your application.
Install just the framework you use. The native executable needs no model
account or framework runtime.

Choose the allowed origins in host code. The tool accepts one URL. Each
call uses a new static reader and checks redirects against the host's
policy. HTTPS is required and private network access is off by default.
Select public, read-only origins that are safe to fetch. An origin rule
allows every path on that origin. Treat returned text as untrusted data.

## Python

Copy [dashdom_adapters.py](dashdom_adapters.py). Each factory loads its
framework on demand. Pass the resulting object to the matching application.
Build the adapter in each process. The closure holds local settings.

```python
import json
from dashdom_adapters import langchain_tool

origin = "https://example.org"
reader = langchain_tool(allow_origins=[origin])
page = json.loads(reader.invoke({"url": origin + "/"}))
print(page["title"])
```

| Factory | Host call | Result |
| --- | --- | --- |
| `langchain_tool` | `reader.invoke({"url": url})` | JSON string |
| `crewai_tool` | `reader.run(url=url)` | JSON string |
| `autogen_tool` | `await reader.run_json({"url": url}, CancellationToken())` with `CancellationToken` from `autogen_core` | JSON string |
| `llamaindex_reader` | `reader.load_data(url)` | One document with text and source metadata |

Page text is limited to the first 4,000 characters. Check `next_offset`
for additional text. These tools make one read. Use the SDK directly to
request subsequent windows.

## JavaScript

Copy [langchain.mjs](langchain.mjs) into a project with the local
`dashdom` package, `@langchain/core` and `zod`.

```js
import {langchainTool} from "./langchain.mjs";

const origin = "https://example.org";
const reader = langchainTool({allowOrigins: [origin]});
const page = JSON.parse(await reader.invoke({url: origin + "/"}));
console.log(page.title);
```

## Local integrations

The [Ollama adapter](ollama_reader.py) uses a trusted, already installed
tool-capable model. Configure [local-only operation](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)
on the Ollama server and check model aliases before using it. The adapter
cannot verify server routing. Set `LOCAL_MODEL` in your application.

```python
import os
from ollama_reader import ollama_reader

ask = ollama_reader(model=os.environ["LOCAL_MODEL"], allow_origins=["https://example.org"])
print(ask("Read https://example.org/ and give me the title."))
```

The adapter sends a question to the [local chat API](https://docs.ollama.com/api/chat)
at `127.0.0.1:11434`. It accepts a single [tool call](https://docs.ollama.com/capabilities/tool-calling)
and supplies the static read to a second chat turn. The answer must be
text. It never executes a follow-up action. Keep secrets out of prompts,
URLs and page content.

The [manual n8n example](n8n/) uses a fixed public URL and the
[local HTTP bridge](../local-api/). It ships inactive with no credential.

## Verification

Local tests used Windows x64, Python 3.13.11 and Node.js 24.22.3.
The five library adapters ran against temporary wheel and npm installations
with the native reader from `9831804`. The fixtures check static text with
scripts disabled, URL-only inputs and blocked direct or redirected reads
outside the allowed origin. No model was called.

| Integration | What ran |
| --- | --- |
| LangChain Core 1.9.8, LlamaIndex Core 0.14.26, CrewAI 1.15.56, AutoGen Core 0.7.5 | [Python adapter tests](test_adapters.py) using each installed library |
| LangChain Core 1.5.7 and Zod 4.6.7 | [JavaScript adapter test](test_langchain.mjs) using the installed libraries |
| Ollama | [Simulated chat server](test_ollama_reader.py) and real native reader |
| n8n | [Workflow file and HTTP checks](n8n/test_workflow.py) with a simulated worker |

For an offline repeat from the repository root, use a trusted Python
site-packages directory containing the four frameworks and a trusted
Node project with the dependencies under `node_modules`. The test creates
a disposable project beneath that Node project. Neither directory needs
DashDOM installed. The optional `--uv PATH` selects an existing uv binary.

```sh
python -B scripts/check_installed_sdk.py target/release/dashdom \
  --python-frameworks /path/to/site-packages --node-frameworks /path/to/project
python -B integrations/frameworks/test_ollama_reader.py target/release/dashdom
python -B integrations/frameworks/n8n/test_workflow.py -v
```

The standard package check omits the two optional framework flags.
For one Python adapter only, run `python -B integrations/frameworks/test_adapters.py target/release/dashdom --framework langchain`
with the corresponding library installed. This last command uses the
source client. The Windows run produced a CrewAI embeddings import warning
and completed all reader checks.

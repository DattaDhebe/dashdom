# Read a static page from self-hosted n8n

[dashdom-read.json](dashdom-read.json) is an inactive workflow with a
[Manual Trigger](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.manualworkflowtrigger/)
and one [HTTP Request](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.httprequest/)
node. Use a deployment supporting HTTP Request 4.5. Each manual run asks
DashDOM for a JSON overview of `https://example.org/` with page scripts off.
The request to the local bridge has a 50-second timeout, skips redirects
and stops on error without retrying. DashDOM applies its own navigation
policy when fetching the public page.

1. Start the [local API](../../local-api/) with a trusted DashDOM executable
   and a fresh `DASHDOM_API_TOKEN`. The n8n execution worker must share the
   bridge's loopback interface and be allowed to reach
   `http://127.0.0.1:8797/v1/read`. n8n Cloud and separate container network
   namespaces cannot use this address. If [network policy](https://docs.n8n.io/hosting/securing/ssrf-protection/)
   blocks loopback, leave the workflow inactive. Keep the bridge private.
2. [Import the local JSON file](https://docs.n8n.io/workflows/export-import/)
   and open **Read with DashDOM**. Bind a local [Header Auth credential](https://docs.n8n.io/integrations/builtin/credentials/httprequest/#using-header-auth)
   with **Name** set to `Authorization`. Enter `Bearer`, one space and the
   same token in **Value**. The export contains no credential or token. Store the
   secret only in the credential manager and the bridge environment.
3. Review the fixed endpoint and body before selecting **Execute Workflow**.
   This fetches the public example page. Treat the returned text as untrusted.

Run `python -B integrations/frameworks/n8n/test_workflow.py -v` from the
repository root for an offline check. It verifies the export and passes the
request through the local API's HTTP parser with a simulated worker. It
does not launch n8n, bind a credential or fetch a page.

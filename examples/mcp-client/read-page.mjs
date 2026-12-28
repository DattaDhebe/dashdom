// node read-page.mjs https://example.com/ [path-to-dashdom]
import { call, withBrowser } from "./client.mjs";

const [url, command = "dashdom"] = process.argv.slice(2);
if (!url) throw new Error("Supply an HTTP(S) URL");

await withBrowser(command, async client => {
  const { tools } = await client.listTools();
  if (!tools.some(t => t.name === "dashdom_navigate")) {
    throw new Error("DashDOM navigation is unavailable");
  }
  const session_id = "reader";
  try {
    const page = await call(client, "dashdom_navigate", {
      session_id, url, javascript: false, view: "text",
    });
    console.log(JSON.stringify(page));
  } finally {
    await call(client, "dashdom_close_session", { session_id });
  }
});

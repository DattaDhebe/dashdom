// A client process owns one DashDOM server. Keep it alive between tool calls.
import { Client } from "@modelcontextprotocol/client";
import { StdioClientTransport } from "@modelcontextprotocol/client/stdio";

export async function withBrowser(command, work, args = ["mcp"]) {
  const client = new Client({ name: "dashdom-example", version: "1.0.0" });
  const transport = new StdioClientTransport({ command, args });
  try {
    await client.connect(transport);
    return await work(client);
  } finally {
    await client.close();
  }
}

export async function call(client, name, args = {}) {
  const result = await client.callTool({ name, arguments: args });
  const text = result.content.find(item => item.type === "text")?.text;
  if (result.isError) throw new Error(text ?? `Failed to call ${name}`);
  return result.structuredContent ?? JSON.parse(text);
}

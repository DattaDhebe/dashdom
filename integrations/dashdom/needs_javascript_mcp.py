"""Optional single-page stdio tool. The operator pins the URL before startup."""

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from needs_javascript import Parser, approved_page, check, valid_inputs


NAME = "dashdom_needs_javascript"
TOOL = {
    "name": NAME,
    "description": ("Compare initial HTML with the updated DOM at the operator-approved URL. "
                    "Supply a unique CSS selector and the exact expected text."),
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": True},
    "inputSchema": {
        "type": "object", "additionalProperties": False, "required": ["selector", "expected"],
        "properties": {
            "selector": {"type": "string", "minLength": 1, "maxLength": 1024},
            "expected": {"type": "string", "minLength": 1, "maxLength": 1000},
        },
    },
}


def serve(binary, url, stream):
    """Process one bounded comparison at a time. No generic browser RPC forwarding."""
    initialized = ready = False

    def reply(rid, **fields):
        print(json.dumps({"jsonrpc": "2.0", "id": rid, **fields}), flush=True)

    while raw := stream.readline(32769):
        if len(raw) > 32768:
            return  # Refuse the rest of an oversized stream.
        try:
            request = json.loads(raw)
        except (ValueError, RecursionError):
            reply(None, error={"code": -32700, "message": "Invalid JSON"})
            continue
        if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
            reply(None, error={"code": -32600, "message": "Invalid request"})
            continue
        method, params = request.get("method"), request.get("params", {})
        if "id" not in request:
            if method == "notifications/initialized" and initialized:
                ready = True
            continue
        rid = request["id"]
        if type(rid) not in (str, int) or not isinstance(params, dict):
            reply(None, error={"code": -32600, "message": "Invalid request"})
        elif method == "ping":
            reply(rid, result={})
        elif method == "initialize" and not initialized:
            initialized = True
            reply(rid, result={"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                               "serverInfo": {"name": "dashdom-page-check", "version": "1.0.0"}})
        elif not ready:
            reply(rid, error={"code": -32002, "message": "Initialize the connection first"})
        elif method == "tools/list":
            reply(rid, result={"tools": [TOOL]})
        elif method == "tools/call":
            args = params.get("arguments")
            if (params.get("name") != NAME or not isinstance(args, dict)
                    or args.keys() != {"selector", "expected"} or not valid_inputs(**args)):
                reply(rid, error={"code": -32602, "message": "Expected selector and expected text"})
                continue
            result = check(binary, url, **args)
            reply(rid, result={"content": [{"type": "text", "text": json.dumps(result)}],
                               "structuredContent": result})
        else:
            reply(rid, error={"code": -32601, "message": "Method not found"})


if __name__ == "__main__":
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--dashdom", default="dashdom")
    parser.add_argument("--approved-url", type=approved_page, required=True)
    options = parser.parse_args()
    serve(options.dashdom, options.approved_url, sys.stdin.buffer)

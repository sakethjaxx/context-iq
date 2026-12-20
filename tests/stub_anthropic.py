"""Offline stand in for the Anthropic Messages endpoint.

Plays back scripted responses with KNOWN token usage so the real Claude Code
binary can be driven end to end for $0. The usage served here is the ground
truth that the tracker is graded against.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StubAnthropic:
    def __init__(self, script):
        """script: list of {"blocks": [...], "usage": {...}}, one per main loop request."""
        self.script = list(script)
        self.served = []      # usage actually served to the main loop, in order
        self.requests = []    # matching request bodies
        self.lock = threading.Lock()
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_HEAD(self):
                self.send_response(200)
                self.end_headers()

            do_GET = do_HEAD

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
                if "count_tokens" in self.path:
                    return self._json({"input_tokens": 1})
                stub._reply(self, body)

            def _json(self, obj):
                data = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self.httpd.shutdown()
        self.httpd.server_close()

    def _reply(self, handler, body):
        with self.lock:
            # Side requests (titles, summaries) carry no tools: do not consume the script.
            if body.get("tools") and self.script:
                step = self.script.pop(0)
                self.served.append(step["usage"])
                self.requests.append(body)
                ident = f"msg_stub_{len(self.served):04d}"
            else:
                step = {"blocks": [{"type": "text", "text": "ok"}],
                        "usage": {"input_tokens": 1, "output_tokens": 1}}
                ident = "msg_stub_side"
        blocks, usage = step["blocks"], step["usage"]
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
        message = {"id": ident, "type": "message", "role": "assistant", "model": body.get("model"),
                   "content": [], "stop_reason": None, "stop_sequence": None,
                   "usage": {**usage, "output_tokens": 1}}
        if not body.get("stream"):
            return handler._json({**message, "content": blocks, "stop_reason": stop, "usage": usage})

        events = [("message_start", {"message": message})]
        for i, b in enumerate(blocks):
            if b["type"] == "text":
                start, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": b["text"]}
            else:
                start = {**b, "input": {}}
                delta = {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}
            events += [("content_block_start", {"index": i, "content_block": start}),
                       ("content_block_delta", {"index": i, "delta": delta}),
                       ("content_block_stop", {"index": i})]
        events += [("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None},
                                      "usage": {"output_tokens": usage["output_tokens"]}}),
                   ("message_stop", {})]
        handler.send_response(200)
        handler.send_header("content-type", "text/event-stream")
        handler.end_headers()
        for name, data in events:
            handler.wfile.write(f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode())
        handler.wfile.flush()

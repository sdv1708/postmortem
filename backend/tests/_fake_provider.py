"""A local server that speaks the Chat Completions format and returns prepared replies."""

from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def reply(*calls, text=None, finish_reason=None, prompt=1000, cached=0, written=0, completion=50):
    """Return one reply. Each call is a tool name and its input, or its raw arguments text."""
    tool_calls = [
        {
            "id": f"call_{index}",
            "type": "function",
            "function": {
                "name": name,
                "arguments": arguments if isinstance(arguments, str) else json.dumps(arguments),
            },
        }
        for index, (name, arguments) in enumerate(calls)
    ]
    message = {"role": "assistant", "content": text, "refusal": None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1,
        "model": "small-model-2026-12-01",
        "choices": [
            {
                "index": 0,
                "message": message,
                "logprobs": None,
                "finish_reason": finish_reason or ("tool_calls" if tool_calls else "stop"),
            }
        ],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
            "prompt_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written},
        },
    }


@dataclass
class Http:
    """One HTTP response. The status 0 closes the connection with no response."""

    status: int
    body: dict | str
    headers: dict[str, str] = field(default_factory=dict)
    delay_s: float = 0
    # Blank characters before the body, one each 50 ms. Some providers send them to keep the
    # connection open.
    blanks: int = 0
    # Bytes that the header promises and the server does not send.
    missing: int = 0


def error(message: str, code: str | None = None) -> dict:
    """Return the body of an OpenAI error response."""
    return {"error": {"message": message, "type": "error", "param": None, "code": code}}


class FakeProvider:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        # A plain dict is a body with the status 200.
        self.replies: list[dict | Http] = []
        self.requests: list[dict] = []
        self.delay_s = 0.0
        self.most_at_one_time = 0


@contextmanager
def fake_provider():
    lock, active = threading.Lock(), []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            headers = {name.lower(): value for name, value in self.headers.items()}
            provider.requests.append({"path": self.path, "headers": headers, **body})
            with lock:
                active.append(self)
                provider.most_at_one_time = max(provider.most_at_one_time, len(active))
            answer = provider.replies.pop(0)
            answer = answer if isinstance(answer, Http) else Http(200, answer)
            time.sleep(provider.delay_s + answer.delay_s)
            with lock:
                active.remove(self)
            if not answer.status:
                return
            is_text = isinstance(answer.body, str)
            content = (answer.body if is_text else json.dumps(answer.body)).encode()
            try:
                self.send_response(answer.status)
                self.send_header("Content-Type", "text/html" if is_text else "application/json")
                self.send_header("Content-Length", str(answer.blanks + len(content) + answer.missing))
                for name, value in answer.headers.items():
                    self.send_header(name, value)
                self.end_headers()
                for _ in range(answer.blanks):
                    self.wfile.write(b" ")
                    time.sleep(0.05)
                self.wfile.write(content)
            except ConnectionError:
                pass  # The client stopped waiting.

        def log_message(self, *args):
            pass

    # With one thread, a request that timed out would hold the retry.
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    provider = FakeProvider(f"http://127.0.0.1:{server.server_port}/v1")
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield provider
    finally:
        server.shutdown()
        thread.join()
        server.server_close()

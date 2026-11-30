"""A partial ChatGPT command must never reach the native shell."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading

agent = Path(__file__).resolve().parents[1] / "main.exe"
action = "```bash\ntouch unexpected\n```"


class Stream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests += 1
        assert self.path == "/chatgpt/codex/responses"
        assert self.headers["Authorization"] == "Bearer test-cap"
        events = [{"type": "response.output_text.delta", "delta": action}]
        if self.server.terminal:
            events.append({"type": self.server.terminal})
        self.send_response(200)
        self.end_headers()
        for event in events:
            self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())


with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Stream) as server:
    cap = Path(tmp) / "cap"
    cap.write_text("test-cap")
    env = dict(os.environ, KYKEON_CHATGPT_BROKER=f"http://127.0.0.1:{server.server_port}",
               MINI_SOMA_CAP_FILE=str(cap))
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        for terminal in (None, "response.failed", "response.incomplete", "error"):
            server.terminal = terminal
            server.requests = 0
            result = subprocess.run([agent, "test"], cwd=tmp, env=env, capture_output=True,
                                    text=True, timeout=15)
            assert result.returncode == 1 and "ChatGPT stream" in result.stderr, result.stderr
            assert server.requests == 1 and not (Path(tmp) / "unexpected").exists()
    finally:
        server.shutdown()
        worker.join()

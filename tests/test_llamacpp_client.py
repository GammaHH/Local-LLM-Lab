import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lab.experiments import make_client  # noqa: E402
from lab.llamacpp_client import LlamaCppClient  # noqa: E402
from lab.ollama_client import OllamaClient  # noqa: E402


class _Server(BaseHTTPRequestHandler):
    model_path = ""
    seen = None

    def _reply(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._reply({"build_info": "b1", "model_path": type(self).model_path})

    def do_POST(self):
        type(self).seen = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self._reply({"choices": [{"finish_reason": "stop", "message": {
            "content": "ok", "reasoning_content": "hm"}}],
            "timings": {"prompt_n": 3, "prompt_ms": 2.0, "predicted_n": 1, "predicted_ms": 4.0}})

    def log_message(self, *args):
        pass


class LlamaCppBackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), _Server)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_options_and_timings_are_translated(self):
        reply = LlamaCppClient(self.url).chat(
            "m", [], options={"num_predict": 5, "seed": 7, "num_ctx": 99}, think=False)
        self.assertEqual(_Server.seen["max_tokens"], 5)
        self.assertNotIn("num_ctx", _Server.seen)
        self.assertEqual(_Server.seen["chat_template_kwargs"], {"enable_thinking": False})
        self.assertEqual((reply["content"], reply["thinking"]), ("ok", "hm"))
        self.assertEqual(reply["metrics"]["eval_duration_ns"], 4_000_000)

    def test_only_a_verified_file_has_a_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / "Qwen4-test.gguf"
            _Server.model_path = str(model)
            client = LlamaCppClient(self.url)
            self.assertIsNone(client.model_digest("Qwen4-test"))
            Path(str(model) + ".verified").write_text("abc")
            self.assertEqual(client.model_digest("Qwen4-test"), "abc")
            self.assertIsNone(client.model_digest("OtherModel"))

    def test_ollama_remains_the_default_backend(self):
        cfg = {"ollama_url": "http://127.0.0.1:11434"}
        self.assertIs(type(make_client(cfg, {"model": "x"})), OllamaClient)
        chosen = make_client(cfg, {"model": "x", "backend": "llamacpp", "base_url": self.url})
        self.assertIs(type(chosen), LlamaCppClient)


if __name__ == "__main__":
    unittest.main()

"""Runpod Serverless 部署脚本（deploy/runpod）的单元测试。"""

import base64
import importlib.util
import os
import stat
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import StringIO
from pathlib import Path

import toml

ROOT = Path(__file__).resolve().parents[2]


def _load(name):
    path = ROOT / "deploy" / "runpod" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"runpod_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


render_config = _load("render_config")
health_proxy = _load("health_proxy")

SECRET = "sk-test-secret-value"


class TestRenderConfig(unittest.TestCase):
    def base(self):
        return toml.load(ROOT / "config.example.toml")

    def test_env_keys_map_to_sections_with_example_types(self):
        env = {
            "MPT_CONFIG__APP__OPENAI_API_KEY": SECRET,
            "MPT_CONFIG__APP__LLM_PROVIDER": "openai",
            "MPT_CONFIG__APP__PEXELS_API_KEYS": "a, b,,c",
            "MPT_CONFIG__APP__PIXABAY_API_KEYS": '["x", "y"]',
            "MPT_CONFIG__APP__ENABLE_REDIS": "true",
            "MPT_CONFIG__APP__REDIS_PORT": "6380",
            "MPT_CONFIG__FISH_AUDIO__API_KEY": SECRET,
            "MPT_CONFIG__LOG_LEVEL": "INFO",
            "MPT_CONFIG__APP__NEW_KEY": "123",
            "UNRELATED": "ignored",
        }
        config, applied = render_config.build_config(self.base(), env)

        self.assertEqual(config["app"]["openai_api_key"], SECRET)
        self.assertEqual(config["app"]["llm_provider"], "openai")
        self.assertEqual(config["app"]["pexels_api_keys"], ["a", "b", "c"])
        self.assertEqual(config["app"]["pixabay_api_keys"], ["x", "y"])
        self.assertIs(config["app"]["enable_redis"], True)
        self.assertEqual(config["app"]["redis_port"], 6380)
        self.assertEqual(config["fish_audio"]["api_key"], SECRET)
        self.assertEqual(config["log_level"], "INFO")
        self.assertEqual(config["app"]["new_key"], "123")
        self.assertIn("app.openai_api_key", applied)
        self.assertEqual(len(applied), 9)

    def test_listen_address_follows_runpod_port(self):
        config, _ = render_config.build_config(self.base(), {})
        self.assertEqual(config["listen_host"], "0.0.0.0")
        self.assertEqual(config["listen_port"], 80)

        config, _ = render_config.build_config(self.base(), {"PORT": "8080"})
        self.assertEqual(config["listen_port"], 8080)

        for bad in ("http", "0", "70000"):
            with self.assertRaises(render_config.ConfigEnvError):
                render_config.build_config(self.base(), {"PORT": bad})

    def test_whole_toml_layer_is_merged_before_single_keys(self):
        document = (
            '[app]\nllm_provider = "deepseek"\ndeepseek_api_key = "from-toml"\n'
            '[proxy]\nhttp = "http://proxy:3128"\n'
        )
        env = {
            "MPT_CONFIG_TOML_B64": base64.b64encode(document.encode()).decode(),
            "MPT_CONFIG__APP__DEEPSEEK_API_KEY": "from-env",
        }
        config, _ = render_config.build_config(self.base(), env)
        self.assertEqual(config["app"]["llm_provider"], "deepseek")
        self.assertEqual(config["app"]["deepseek_api_key"], "from-env")
        self.assertEqual(config["proxy"]["http"], "http://proxy:3128")
        # 未在 TOML 中出现的默认值保留下来。
        self.assertEqual(config["whisper"]["device"], "cpu")

        config, _ = render_config.build_config(
            self.base(), {"MPT_CONFIG_TOML": document}
        )
        self.assertEqual(config["app"]["deepseek_api_key"], "from-toml")

    def test_errors_never_include_values(self):
        cases = [
            {"MPT_CONFIG__APP__ENABLE_REDIS": SECRET},
            {"MPT_CONFIG__APP__REDIS_PORT": SECRET},
            {"MPT_CONFIG__APP__PEXELS_API_KEYS": "[" + SECRET},
            {"MPT_CONFIG__APP__PEXELS_API_KEYS": '["' + SECRET + '"'},
            {"MPT_CONFIG__APP": SECRET},
            {"MPT_CONFIG__A__B__C": SECRET},
            {"MPT_CONFIG__LOG_LEVEL__X": SECRET},
            {"MPT_CONFIG_TOML": f"api_key = {SECRET}"},
            {"MPT_CONFIG_TOML_B64": SECRET},
            {"MPT_CONFIG_TOML": "a = 1", "MPT_CONFIG_TOML_B64": "YSA9IDE="},
        ]
        for env in cases:
            with self.subTest(env=list(env)):
                with self.assertRaises(render_config.ConfigEnvError) as caught:
                    render_config.build_config(self.base(), env)
                self.assertNotIn(SECRET, str(caught.exception))

    def test_main_writes_private_file_and_logs_only_key_names(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "config.toml"
            stderr = StringIO()
            old_env = os.environ.copy()
            os.environ["MPT_CONFIG__APP__OPENAI_API_KEY"] = SECRET
            os.environ["PORT"] = "8081"
            try:
                with redirect_stderr(stderr):
                    code = render_config.main(
                        [
                            "--example",
                            str(ROOT / "config.example.toml"),
                            "--output",
                            str(output),
                        ]
                    )
            finally:
                os.environ.clear()
                os.environ.update(old_env)

            self.assertEqual(code, 0)
            written = toml.load(output)
            self.assertEqual(written["app"]["openai_api_key"], SECRET)
            self.assertEqual(written["listen_port"], 8081)
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o600)
            self.assertIn("app.openai_api_key", stderr.getvalue())
            self.assertNotIn(SECRET, stderr.getvalue())

    def test_main_reports_invalid_input_without_writing(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "config.toml"
            stderr = StringIO()
            old_env = os.environ.copy()
            os.environ["MPT_CONFIG__APP__REDIS_PORT"] = SECRET
            try:
                with redirect_stderr(stderr):
                    code = render_config.main(["--output", str(output)])
            finally:
                os.environ.clear()
                os.environ.update(old_env)

            self.assertEqual(code, 1)
            self.assertFalse(output.exists())
            self.assertNotIn(SECRET, stderr.getvalue())


class _Api(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self):  # noqa: N802
        self.send_response(type(self).status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format, *args):  # noqa: A002
        return


class TestHealthProxy(unittest.TestCase):
    def serve(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server.server_address[1]

    def test_maps_api_state_to_runpod_codes(self):
        port = self.serve(_Api)
        self.assertEqual(health_proxy.api_status(port), 200)

        class Failing(_Api):
            status = 500

        self.assertEqual(health_proxy.api_status(self.serve(Failing)), 503)

        # 端口尚无监听进程：API 仍在启动，Runpod 约定返回 204。
        probe = ThreadingHTTPServer(("127.0.0.1", 0), _Api)
        free_port = probe.server_address[1]
        probe.server_close()
        self.assertEqual(health_proxy.api_status(free_port), 204)

    def test_handler_serves_only_health_path(self):
        api_port = self.serve(_Api)
        original = health_proxy.API_PORT
        health_proxy.API_PORT = api_port
        self.addCleanup(setattr, health_proxy, "API_PORT", original)
        # api_status 的默认参数在导入时绑定，测试中改为读取当前端口。
        original_status = health_proxy.api_status
        health_proxy.api_status = lambda: original_status(health_proxy.API_PORT)
        self.addCleanup(setattr, health_proxy, "api_status", original_status)

        health_port = self.serve(health_proxy.HealthHandler)
        import http.client

        for path, expected in (("/ping", 200), ("/ping?x=1", 200), ("/other", 404)):
            connection = http.client.HTTPConnection("127.0.0.1", health_port)
            connection.request("GET", path)
            response = connection.getresponse()
            body = response.read()
            connection.close()
            self.assertEqual(response.status, expected, path)
            if expected == 200:
                self.assertEqual(body, b'"pong"')


if __name__ == "__main__":
    unittest.main()

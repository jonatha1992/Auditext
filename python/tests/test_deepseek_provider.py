import json
import os
import runpy
import unittest
from io import BytesIO
from unittest import mock

from infrastructure.services import deepseek_provider, provider_chain


class DeepSeekPayloadTests(unittest.TestCase):
    def test_posts_flash_without_thinking_and_preserves_model_override(self):
        for env, expected_model in (({}, "deepseek-flash"),
                                    ({"DEEPSEEK_MODEL": " deepseek-pro "}, "deepseek-pro")):
            with self.subTest(model=expected_model), \
                    mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch("dotenv.load_dotenv"):
                provider = runpy.run_path(deepseek_provider.__file__)
            response = BytesIO(b'{"choices":[{"message":{"content":"Una cola."}}]}')
            with mock.patch("urllib.request.urlopen", return_value=response) as send:
                result = provider["_request"]("clave-sintetica", "¿Qué usa BFS?", 48, [], "Breve.", 4, None)
            self.assertEqual(result, "Una cola.")
            send.assert_called_once()
            request = send.call_args.args[0]
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.full_url, "https://api.deepseek.com/chat/completions")
            self.assertEqual(json.loads(request.data), {
                "model": expected_model,
                "thinking": {"type": "disabled"},
                "messages": [
                    {"role": "system", "content": "Breve."},
                    {"role": "user", "content": "¿Qué usa BFS?"},
                ],
                "temperature": 0.2,
                "max_tokens": 48,
                "stream": False,
            })


class DeepSeekChainTests(unittest.TestCase):
    def test_deepseek_leads_the_chain_when_configured(self):
        with mock.patch.object(deepseek_provider.pool, "is_configured", return_value=True), \
                mock.patch.object(deepseek_provider, "is_configured", return_value=True):
            names = [name for name, _ in provider_chain.fallback_providers()]
        self.assertEqual(names[0], "DeepSeek")

    def test_generate_returns_text_and_clears_cooldown(self):
        with mock.patch.object(deepseek_provider.pool, "is_configured", return_value=True), \
                mock.patch.object(deepseek_provider.pool, "available", return_value=["k1"]), \
                mock.patch.object(deepseek_provider.pool, "clear_cooldown") as clear, \
                mock.patch.object(deepseek_provider, "_request", return_value="Inestable."):
            self.assertEqual(deepseek_provider.generate("¿estable?"), "Inestable.")
        clear.assert_called_once_with("k1")

    def test_permanent_error_stops_rotation(self):
        boom = deepseek_provider.DeepSeekError("HTTP 401 invalid key")
        with mock.patch.object(deepseek_provider.pool, "is_configured", return_value=True), \
                mock.patch.object(deepseek_provider.pool, "available", return_value=["k1", "k2"]), \
                mock.patch.object(deepseek_provider, "classify_error", return_value=deepseek_provider.PERMANENT), \
                mock.patch.object(deepseek_provider, "_request", side_effect=boom) as request:
            with self.assertRaises(deepseek_provider.DeepSeekError):
                deepseek_provider.generate("hola")
        self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()

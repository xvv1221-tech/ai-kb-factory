from __future__ import annotations

import unittest
from pathlib import Path

from kb_harness.config_loader import load_json_config, load_llm_gateway_config
from kb_harness.embedding_gateway import load_embedding_config
from kb_harness.llm_gateway import load_gateway_config

REPO_ROOT = Path(__file__).resolve().parents[1]


class DeepSeekConfigExamplesTest(unittest.TestCase):
    def test_llm_config_example_declares_openai_compatible_and_deepseek(self) -> None:
        config = load_llm_gateway_config(REPO_ROOT / "configs")
        self.assertIn("openai_compatible", config["providers"])
        self.assertIn("deepseek", config["providers"])
        self.assertTrue(config["providers"]["deepseek"]["json_mode"])
        self.assertEqual(config["providers"]["deepseek"]["base_url"], "https://api.deepseek.com")
        self.assertEqual(config["providers"]["deepseek"]["model"], "deepseek-v4-flash")
        self.assertIn("budget_usd_limit", config["defaults"])
        self.assertFalse(config["defaults"]["vision_enabled"])

        deepseek = load_gateway_config(REPO_ROOT, mode="real", provider_override="deepseek")
        self.assertEqual(deepseek.provider, "deepseek")
        self.assertEqual(deepseek.base_url, "https://api.deepseek.com")
        self.assertEqual(deepseek.model, "deepseek-v4-flash")

    def test_embedding_config_example_declares_openai_compatible_and_deepseek(self) -> None:
        config = load_json_config(REPO_ROOT / "configs/embedding_config.example.json", required_keys=["providers", "defaults"])
        self.assertIn("openai_compatible", config["providers"])
        self.assertIn("deepseek", config["providers"])
        self.assertEqual(config["providers"]["openai_compatible"]["api_key_env"], "EMBEDDING_API_KEY")
        self.assertEqual(config["providers"]["deepseek"]["base_url"], "https://api.deepseek.com")

        embedding = load_embedding_config(REPO_ROOT, provider_override="openai_compatible")
        self.assertEqual(embedding["provider"], "openai_compatible")
        self.assertEqual(embedding["base_url"], "https://api.openai.com/v1")


if __name__ == "__main__":
    unittest.main()

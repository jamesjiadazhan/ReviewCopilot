"""Model configuration: OpenAI Flex processing prices and validation (no API calls)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reviewcopilot import llm  # noqa: E402


def cfg(**kw):
    return llm.ModelConfig.from_request({"provider": "openai", "model": "gpt-6-luna", "api_key": "x", **kw})


class TestFlex(unittest.TestCase):
    def test_flex_uses_half_price(self):
        std, flex = cfg(), cfg(service_tier="flex")
        self.assertEqual((flex.input_price, flex.output_price), (std.input_price / 2, std.output_price / 2))
        self.assertEqual(flex.public()["service_tier"], "flex")

    def test_explicit_prices_win(self):
        self.assertEqual(cfg(service_tier="flex", input_price=1, output_price=2).input_price, 1)

    def test_flex_rejected_where_unavailable(self):
        with self.assertRaises(ValueError):
            cfg(model="gpt-6.3-astra", service_tier="flex")
        with self.assertRaises(ValueError):
            llm.ModelConfig.from_request({"provider": "anthropic", "model": "claude-haiku-5-5", "api_key": "x",
                                          "service_tier": "flex"})


if __name__ == "__main__":
    unittest.main()

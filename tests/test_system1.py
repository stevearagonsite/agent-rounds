import io
import json
import unittest

import system1


class StubProvider:
    def __init__(self, answer=None, error=None):
        self.answer, self.error, self.calls = answer, error, 0

    def decide(self, decision, prompt, options, context=None):
        self.calls += 1
        if self.error:
            raise system1.ProviderError(self.error)
        return self.answer


def cfg(mode, **kw):
    return dict({"provider": "openai", "model": "m", "min_confidence": 0.7,
                 "decisions": {"prioritize": mode}}, **kw)


OPTS = ["A-1", "A-2"]


class ModesTest(unittest.TestCase):
    def test_off_never_calls(self):
        p = StubProvider({"choice": "A-2", "confidence": 1, "rationale": ""})
        res = system1.decide(cfg("off"), "prioritize", OPTS, "A-1", "q", provider=p)
        self.assertEqual((res["choice"], res["source"], p.calls), ("A-1", "core", 0))

    def test_shadow_logs_but_keeps_core(self):
        logged = []
        p = StubProvider({"choice": "A-2", "confidence": 0.99, "rationale": "older"})
        res = system1.decide(cfg("shadow"), "prioritize", OPTS, "A-1", "q", provider=p, log=logged.append)
        self.assertEqual((res["choice"], res["source"], res["agree"]), ("A-1", "core", False))
        self.assertEqual(logged[0]["system1"]["choice"], "A-2")

    def test_primary_uses_confident_valid_answer(self):
        p = StubProvider({"choice": "A-2", "confidence": 0.9, "rationale": ""})
        res = system1.decide(cfg("primary"), "prioritize", OPTS, "A-1", "q", provider=p)
        self.assertEqual((res["choice"], res["source"]), ("A-2", "system1"))

    def test_primary_falls_back(self):
        cases = [
            StubProvider({"choice": "A-2", "confidence": 0.5, "rationale": ""}),
            StubProvider({"choice": "Z-9", "confidence": 0.99, "rationale": ""}),
            StubProvider(error="timeout"),
        ]
        for p in cases:
            res = system1.decide(cfg("primary"), "prioritize", OPTS, "A-1", "q", provider=p)
            self.assertEqual((res["choice"], res["source"]), ("A-1", "core"))
            self.assertTrue(res["error"])

    def test_missing_key_falls_back_without_raising(self):
        res = system1.decide(cfg("primary", api_key_env="SYSTEM1_TEST_KEY_THAT_IS_NOT_SET"), "prioritize",
                             OPTS, "A-1", "q")
        self.assertEqual(res["source"], "core")
        self.assertIn("SYSTEM1_TEST_KEY_THAT_IS_NOT_SET", res["error"])

    def test_bad_core_choice(self):
        with self.assertRaises(ValueError):
            system1.decide(cfg("off"), "prioritize", OPTS, "B-1", "q")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class HttpProviderTest(unittest.TestCase):
    def capture(self, name, conf, env):
        seen = {}

        def opener(req, timeout):
            seen["url"], seen["headers"], seen["body"] = req.full_url, dict(req.header_items()), json.loads(req.data)
            content = 'Sure: {"choice": "A-2", "confidence": 0.8, "rationale": "smaller"}'
            return FakeResponse(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

        prov = system1.make_provider(dict(conf, provider=name), env=env, opener=opener)
        answer = prov.decide("prioritize", "q", OPTS)
        return seen, answer

    def test_jev_openrouter_defaults(self):
        seen, answer = self.capture("jev-openrouter", {}, {"OPENROUTER_API_KEY": "k"})
        self.assertEqual(seen["url"], "https://openrouter.ai/api/v1/chat/completions")
        self.assertEqual(seen["body"]["model"], "typesafe/jev-router")
        self.assertEqual(seen["headers"]["Authorization"], "Bearer k")
        self.assertEqual(answer, {"choice": "A-2", "confidence": 0.8, "rationale": "smaller"})

    def test_azure_uses_endpoint_env_and_api_key_header(self):
        seen, _ = self.capture("azure-foundry", {"model": "my-deployment"},
                               {"AZURE_OPENAI_ENDPOINT": "https://res.example/", "AZURE_OPENAI_API_KEY": "k"})
        self.assertEqual(seen["url"], "https://res.example/openai/v1/chat/completions")
        self.assertEqual(seen["headers"]["Api-key"], "k")

    def test_cloudflare_account_from_env(self):
        seen, _ = self.capture("cloudflare-workers-ai", {"model": "@cf/some/model"},
                               {"CLOUDFLARE_ACCOUNT_ID": "acc", "CLOUDFLARE_API_TOKEN": "t"})
        self.assertEqual(seen["url"], "https://api.cloudflare.com/client/v4/accounts/acc/ai/v1/chat/completions")

    def test_openai_custom_key_env_and_endpoint(self):
        seen, _ = self.capture("openai", {"model": "m", "api_key_env": "MY_KEY", "endpoint_env": "MY_BASE"},
                               {"MY_KEY": "k", "MY_BASE": "http://localhost:9/v1"})
        self.assertEqual(seen["url"], "http://localhost:9/v1/chat/completions")

    def test_requires_model_and_key(self):
        with self.assertRaises(system1.ProviderError):
            system1.make_provider({"provider": "openai"}, env={"OPENAI_API_KEY": "k"})
        with self.assertRaises(system1.ProviderError):
            system1.make_provider({"provider": "openai", "model": "m"}, env={})

    def test_command_provider(self):
        prov = system1.make_provider({"provider": "command",
                                      "command": "cat >/dev/null; echo '{\"choice\":\"A-1\",\"confidence\":1}'"})
        self.assertEqual(prov.decide("prioritize", "q", OPTS)["choice"], "A-1")


if __name__ == "__main__":
    unittest.main()

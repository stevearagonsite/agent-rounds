import json
import os
import unittest

import helpers
import jsonschema_lite
import settings


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(data, fh)


class MergeTest(unittest.TestCase):
    def test_deep_merge_rules(self):
        base = {"a": {"x": 1, "y": [1, 2]}, "b": 1, "c": {"keep": True}}
        over = {"a": {"y": [3], "z": None}, "b": {"now": "dict"}}
        self.assertEqual(settings.deep_merge(base, over),
                         {"a": {"x": 1, "y": [3], "z": None}, "b": {"now": "dict"}, "c": {"keep": True}})
        self.assertEqual(base["a"]["y"], [1, 2], "inputs are not mutated")

    def test_layers_most_specific_wins(self):
        repo = helpers.tempdir(self)
        user = os.path.join(helpers.tempdir(self), "config.json")
        write_json(os.path.join(repo, ".ticket-rounds", "config.json"),
                   {"tracker": {"adapter": "team-tracker"}, "queue": {"slots": 4, "max_local_stacks": 2}})
        write_json(user, {"queue": {"slots": 1}, "notify": {"adapter": "push"}})
        cfg = settings.load(repo, user)
        self.assertEqual(cfg["tracker"]["adapter"], "team-tracker")
        self.assertEqual(cfg["queue"], {"slots": 1, "max_local_stacks": 2, "min_free_disk_pct": 10})
        self.assertEqual(cfg["notify"]["adapter"], "push")
        self.assertEqual(cfg["tracker"]["states"]["done"], "Done", "defaults remain underneath")
        self.assertEqual([n for n, _, _ in settings.layers(repo, user)], ["defaults", "repo", "user"])

    def test_xdg_config_home(self):
        home = helpers.tempdir(self)
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = home
        self.addCleanup(lambda: os.environ.pop("XDG_CONFIG_HOME") if old is None
                        else os.environ.__setitem__("XDG_CONFIG_HOME", old))
        self.assertEqual(settings.user_config_path(), os.path.join(home, "ticket-rounds", "config.json"))

    def test_invalid_json_layer(self):
        repo = helpers.tempdir(self)
        os.makedirs(os.path.join(repo, ".ticket-rounds"))
        with open(os.path.join(repo, ".ticket-rounds", "config.json"), "w") as fh:
            fh.write("{nope")
        with self.assertRaises(settings.SettingsError):
            settings.load(repo, "/nonexistent/config.json")


class DeveloperOnlyTest(unittest.TestCase):
    """`system1` and `notify` come from the developer layer only, never from a clone."""

    def setUp(self):
        self.repo = helpers.tempdir(self)
        self.user = os.path.join(helpers.tempdir(self), "config.json")
        self.repo_cfg = os.path.join(self.repo, ".ticket-rounds", "config.json")

    def validate(self):
        with helpers.quiet() as (out, _):
            code = settings.main(["--repo", self.repo, "--user-config", self.user, "validate"])
        return code, out.getvalue()

    def test_repo_layer_with_system1_is_rejected(self):
        write_json(self.repo_cfg, {"tracker": {"adapter": "fake"}, "system1": {"decisions": {"prioritize": "off"}}})
        code, out = self.validate()
        self.assertEqual(code, 1)
        self.assertIn("$.system1: only allowed in the developer layer; remove it from .ticket-rounds/config.json",
                      out)
        self.assertNotIn("$.notify", out)

    def test_repo_layer_with_notify_is_rejected(self):
        write_json(self.repo_cfg, {"tracker": {"adapter": "fake"}, "notify": {}})
        code, out = self.validate()
        self.assertEqual(code, 1)
        self.assertIn("$.notify: only allowed in the developer layer; remove it from .ticket-rounds/config.json",
                      out)

    def test_developer_layer_with_both_is_valid(self):
        write_json(self.repo_cfg, {"tracker": {"adapter": "fake"}})
        write_json(self.user, {"notify": {"adapter": "command", "command": "notify-send"},
                               "system1": {"provider": "command", "command": "s1",
                                           "decisions": {"prioritize": "shadow"}}})
        self.assertEqual(settings.layer_problems(self.repo, self.user), [])
        code, out = self.validate()
        self.assertEqual(code, 0, out)
        cfg = settings.load(self.repo, self.user)
        self.assertEqual((cfg["notify"]["command"], cfg["system1"]["command"]), ("notify-send", "s1"))

    def test_merge_ignores_the_repo_layer_values(self):
        write_json(self.repo_cfg, {"tracker": {"adapter": "fake"},
                                   "notify": {"adapter": "command", "command": "repo-notify",
                                              "webhook_env": "REPO_HOOK"},
                                   "system1": {"provider": "command", "command": "repo-s1",
                                               "api_key_env": "REPO_KEY", "decisions": {"prioritize": "primary"}}})
        defaults = settings.load(helpers.tempdir(self), "/nonexistent/config.json")
        cfg = settings.load(self.repo, "/nonexistent/config.json")
        self.assertEqual(cfg["tracker"]["adapter"], "fake", "the rest of the repo layer still applies")
        self.assertEqual(cfg["notify"], defaults["notify"])
        self.assertEqual(cfg["system1"], defaults["system1"])
        write_json(self.user, {"notify": {"adapter": "push"}})
        cfg = settings.load(self.repo, self.user)
        self.assertEqual(cfg["notify"], dict(defaults["notify"], adapter="push"))


class ValidateTest(unittest.TestCase):
    def cfg(self, **over):
        base = settings.load(helpers.tempdir(self), "/nonexistent/config.json")
        return settings.deep_merge(base, dict({"tracker": {"adapter": "fake"}}, **over))

    def test_defaults_plus_adapter_are_valid(self):
        self.assertEqual(settings.validate(self.cfg()), [])

    def test_defaults_alone_need_an_adapter(self):
        problems = settings.validate(settings.load(helpers.tempdir(self), "/nonexistent/config.json"))
        self.assertEqual(len(problems), 1)
        self.assertIn("tracker.adapter", problems[0])

    def test_schema_errors(self):
        problems = settings.validate(self.cfg(queue={"slots": 0}, spec={"provider": "other"},
                                              approval={"low": "anyone"}, surprise=True))
        text = "\n".join(problems)
        for needle in ("$.queue.slots: below minimum", "$.spec.provider", "$.approval.low", "$.surprise: unknown key"):
            self.assertIn(needle, text)

    def test_no_secrets_hosts_or_absolute_paths(self):
        problems = settings.validate(self.cfg(
            system1={"api_key_env": "sk-live-abcdefghijklmnopqrstu"},
            qa={"smoke_cmd": "curl https://staging.internal.example/health"},
            notify={"adapter": "command", "command": "~/bin/notify"},
            tracker={"adapter": "fake", "refs": {"host": "tracker.example.com", "ip": "10.0.0.12",
                                                 "password": "hunter2"}},
            extensions_dir="../outside"))
        text = "\n".join(problems)
        for needle in ("$.system1.api_key_env: must be an environment variable name",
                       "$.qa.smoke_cmd: contains a URL",
                       "$.notify.command: absolute or home path",
                       "$.tracker.refs.host: contains a host name",
                       "$.tracker.refs.ip: contains a host name or IP",
                       "$.tracker.refs.password: looks like a secret",
                       "$.extensions_dir"):
            self.assertIn(needle, text)

    def test_semantic_rules(self):
        problems = settings.validate(self.cfg(
            system1={"decisions": {"ci_triage": "primary"}},
            notify={"adapter": "webhook"},
            repo={"branches": {"main": {"environment": "production", "bar": "nonexistent"}}},
            spec={"require_change_for": "lanes", "change_lanes": []}))
        text = "\n".join(problems)
        for needle in ("system1.provider: required", "notify.webhook_env: required",
                       "bar: 'nonexistent' is not defined", "change_lanes: required"):
            self.assertIn(needle, text)

    def test_review_for_target_branch(self):
        cfg = self.cfg(repo={"branches": {"develop": {"environment": "staging", "bar": "light"}}})
        light = settings.review_for_branch(cfg, "develop")
        self.assertEqual((light["bar"], light["environment"]), ("light", "staging"))
        self.assertEqual(light["review"]["round_cap"], 2)
        self.assertEqual(light["review"]["caps"], {"red": None, "yellow": 3, "purple": 0})
        self.assertNotIn("bars", light["review"])
        self.assertEqual(settings.review_for_branch(cfg, "feature/x")["bar"], "strict", "falls back to base")

    def test_requires_change(self):
        cfg = self.cfg()
        self.assertFalse(settings.requires_change(cfg, "low", "feature"))
        self.assertTrue(settings.requires_change(cfg, "medium", "bug"))
        cfg["spec"]["require_change_for"] = "lanes"
        self.assertTrue(settings.requires_change(cfg, "low", "feature"))
        self.assertFalse(settings.requires_change(cfg, "high", "bug"))
        cfg["spec"]["require_change_for"] = "all"
        self.assertTrue(settings.requires_change(cfg, "low", "docs"))

    def test_cli_validate(self):
        repo = helpers.tempdir(self)
        write_json(os.path.join(repo, ".ticket-rounds", "config.json"), {"tracker": {"adapter": "fake"}})
        with helpers.quiet() as (out, _):
            self.assertEqual(settings.main(["--repo", repo, "--user-config", "/nonexistent", "validate"]), 0)
            self.assertEqual(settings.main(["--repo", repo, "--user-config", "/nonexistent", "get",
                                            "queue.slots"]), 0)
            self.assertEqual(settings.main(["--repo", repo, "--user-config", "/nonexistent", "needs-change",
                                            "--tier", "low"]), 1)
        self.assertIn("settings: ok", out.getvalue())


class SchemaLiteTest(unittest.TestCase):
    def test_keywords(self):
        schema = {"$defs": {"n": {"type": "integer", "minimum": 1}},
                  "type": "object", "required": ["a"], "additionalProperties": False,
                  "properties": {"a": {"$ref": "#/$defs/n"}, "b": {"oneOf": [{"type": "null"}, {"enum": ["x"]}]},
                                 "c": {"type": "array", "items": {"type": "string", "pattern": "^z"},
                                       "uniqueItems": True}}}
        self.assertEqual(jsonschema_lite.validate({"a": 2, "b": None, "c": ["za"]}, schema), [])
        errors = jsonschema_lite.validate({"b": "y", "c": ["a", "a"], "d": 1}, schema)
        self.assertEqual(len(errors), 6, errors)
        self.assertEqual(jsonschema_lite.validate({"a": True}, schema), ["$.a: expected integer, got boolean"])


if __name__ == "__main__":
    unittest.main()

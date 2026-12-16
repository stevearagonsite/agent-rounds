import json
import os
import shutil
import unittest

import helpers
import install_schema
import spec_check
import yaml_lite

FIX = os.path.join(helpers.FIXTURES, "spec_check")
FAKE = os.path.join(helpers.FAKE_BIN, "openspec")
PKG_SCHEMA = os.path.join(helpers.SPEC, "openspec", "schemas", "spec-plan")


class SpecCheckTest(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.tempdir(self)
        os.makedirs(os.path.join(self.repo, "openspec", "schemas"))
        shutil.copytree(PKG_SCHEMA, os.path.join(self.repo, "openspec", "schemas", "spec-plan"))
        self.use_config("config-good.yaml")
        for var in ("FAKE_OPENSPEC_VERSION", "FAKE_OPENSPEC_VALIDATE_EXIT", "FAKE_OPENSPEC_SCHEMA_EXIT"):
            self.addCleanup(os.environ.pop, var, None)

    def use_config(self, name):
        shutil.copy(os.path.join(FIX, name), os.path.join(self.repo, "openspec", "config.yaml"))

    def use_schema(self, name):
        shutil.copy(os.path.join(FIX, name), os.path.join(self.repo, "openspec", "schemas", "spec-plan",
                                                          "schema.yaml"))

    def run_check(self, **kw):
        rep = spec_check.check(self.repo, openspec_bin=FAKE, **kw)
        return rep, {c["id"]: c for c in rep.checks}

    def test_good_config_passes(self):
        rep, checks = self.run_check()
        self.assertTrue(rep.ok, rep.checks)
        self.assertEqual(list(checks), ["cli", "config", "schema_ref", "context", "specs_artifact",
                                        "tracker_artifact", "apply_requires", "apply_archive", "schema_valid",
                                        "validate"])

    def test_openspec_rejects_the_schema(self):
        # a schema whose template is missing passes the structural checks, yet OpenSpec cannot use it
        os.environ["FAKE_OPENSPEC_SCHEMA_EXIT"] = "1"
        rep, checks = self.run_check()
        self.assertFalse(rep.ok)
        self.assertFalse(checks["schema_valid"]["ok"])
        self.assertIn("tracker.md", checks["schema_valid"]["detail"])

    def test_cli_missing_or_old(self):
        rep = spec_check.check(self.repo, openspec_bin=os.path.join(self.repo, "no-such-openspec"))
        self.assertFalse(rep.ok)
        os.environ["FAKE_OPENSPEC_VERSION"] = "2.0.9"
        rep, checks = self.run_check(min_cli="2.1")
        self.assertFalse(checks["cli"]["ok"])
        os.environ["FAKE_OPENSPEC_VERSION"] = "2.10.0"
        self.assertTrue(self.run_check(min_cli="2.9.1")[1]["cli"]["ok"], "numeric, not lexical, comparison")

    def test_missing_config(self):
        os.remove(os.path.join(self.repo, "openspec", "config.yaml"))
        rep, checks = self.run_check()
        self.assertFalse(checks["config"]["ok"])
        self.assertFalse(checks["validate"]["ok"])

    def test_empty_context(self):
        self.use_config("config-empty-context.yaml")
        self.assertFalse(self.run_check()[1]["context"]["ok"])

    def test_schema_not_in_project(self):
        self.use_config("config-unknown-schema.yaml")
        rep, checks = self.run_check()
        self.assertFalse(checks["schema_ref"]["ok"])
        self.assertNotIn("specs_artifact", checks)

    def test_expected_schema(self):
        self.assertFalse(self.run_check(expect_schema="other")[1]["schema_ref"]["ok"])

    def test_schema_without_tracker(self):
        self.use_schema("schema-no-tracker.yaml")
        checks = self.run_check()[1]
        self.assertTrue(checks["specs_artifact"]["ok"])
        self.assertFalse(checks["tracker_artifact"]["ok"])
        self.assertFalse(checks["apply_requires"]["ok"])

    def test_tracker_must_require_specs(self):
        self.use_schema("schema-tracker-without-specs.yaml")
        self.assertFalse(self.run_check()[1]["tracker_artifact"]["ok"])

    def test_apply_must_require_pointer_and_end_with_archive(self):
        self.use_schema("schema-apply-without-archive.yaml")
        checks = self.run_check()[1]
        self.assertTrue(checks["tracker_artifact"]["ok"])
        self.assertFalse(checks["apply_requires"]["ok"])
        self.assertFalse(checks["apply_archive"]["ok"])

    def test_validate_strict_failure(self):
        os.environ["FAKE_OPENSPEC_VALIDATE_EXIT"] = "1"
        rep, checks = self.run_check()
        self.assertFalse(rep.ok)
        self.assertIn("1 failed", checks["validate"]["detail"])

    def test_cli_exit_codes(self):
        with helpers.quiet() as (out, _):
            self.assertEqual(spec_check.main(["--root", self.repo, "--openspec-bin", FAKE, "--json"]), 0)
        self.assertTrue(json.loads(out.getvalue())["ok"])
        self.use_config("config-empty-context.yaml")
        with helpers.quiet():
            self.assertEqual(spec_check.main(["--root", self.repo, "--openspec-bin", FAKE]), 1)

    @unittest.skipUnless(os.environ.get("OPENSPEC_BIN"), "set OPENSPEC_BIN to run against a real OpenSpec CLI")
    def test_real_openspec(self):
        rep = spec_check.check(self.repo, openspec_bin=os.environ["OPENSPEC_BIN"])
        self.assertTrue(rep.ok, rep.checks)


class InstallSchemaTest(unittest.TestCase):
    def test_installs_into_empty_repo_and_is_idempotent(self):
        repo = helpers.tempdir(self)
        res = install_schema.install(repo, "en", "es")
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["actions"]), 2)
        cfg = yaml_lite.load_file(os.path.join(repo, "openspec", "config.yaml"))
        self.assertEqual(cfg["schema"], "spec-plan")
        self.assertIn("Write specs in English.", cfg["context"])
        self.assertIn("Spanish", cfg["context"])
        self.assertTrue(spec_check.check(repo, openspec_bin=FAKE).ok)
        self.assertEqual(install_schema.install(repo)["actions"], [])

    def test_never_overwrites(self):
        repo = helpers.tempdir(self)
        os.makedirs(os.path.join(repo, "openspec"))
        with open(os.path.join(repo, "openspec", "config.yaml"), "w") as fh:
            fh.write("schema: spec-driven\n")
        res = install_schema.install(repo)
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["problems"]), 2)
        with open(os.path.join(repo, "openspec", "config.yaml")) as fh:
            self.assertEqual(fh.read(), "schema: spec-driven\n")

    def test_dry_run_writes_nothing(self):
        repo = helpers.tempdir(self)
        install_schema.install(repo, dry_run=True)
        self.assertFalse(os.path.exists(os.path.join(repo, "openspec")))


class YamlLiteTest(unittest.TestCase):
    def test_subset(self):
        doc = yaml_lite.loads(
            "a: 1\n"
            "b: 'it''s'\n"
            "c: [x, \"y z\", 3]\n"
            "d:\n"
            "- one\n"
            "- k: v\n"
            "  k2: true\n"
            "e: |\n"
            "  line 1\n"
            "\n"
            "  line 2\n"
            "f: >-\n"
            "  folded\n"
            "  text\n"
            "g: null  # comment\n"
            "h: url#notacomment\n")
        self.assertEqual(doc, {"a": 1, "b": "it's", "c": ["x", "y z", 3], "d": ["one", {"k": "v", "k2": True}],
                               "e": "line 1\n\nline 2\n", "f": "folded text", "g": None, "h": "url#notacomment"})

    def test_errors(self):
        with self.assertRaises(yaml_lite.YamlError):
            yaml_lite.loads("a: {b: 1}\n")
        with self.assertRaises(yaml_lite.YamlError):
            yaml_lite.loads("a: 1\n   b: 2\n")

    def test_reads_packaged_schema(self):
        schema = yaml_lite.load_file(os.path.join(PKG_SCHEMA, "schema.yaml"))
        self.assertEqual([a["id"] for a in schema["artifacts"]], ["specs", "tracker"])
        self.assertEqual(schema["apply"]["requires"], ["tracker"])
        self.assertIsNone(schema["apply"]["tracks"])


if __name__ == "__main__":
    unittest.main()

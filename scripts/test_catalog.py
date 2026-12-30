"""Run with python -m unittest discover -s scripts."""

import json
import tempfile
import unittest
from pathlib import Path

import catalog


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.product = catalog.PRODUCTS["pazir"]
        self.repo = "pazir"
        self.tag = "v1.0.12"
        self.version = "1.0.12"
        self.commit = "8" * 40
        self.digest = "sha256:" + "a" * 64
        self.pin = "ghcr.io/resana-ai/charts/pazira@" + self.digest
        self.index = {
            "chart": "pazira",
            "version": self.version,
            "preview": False,
            "revision": self.commit,
            "workloads": 4,
            "images": {
                target: {
                    "target": target,
                    "revision": self.commit,
                    "version": self.version,
                    "digest": self.digest,
                    "preview": False,
                    "repository": "ghcr.io/resana-ai/" + name,
                }
                for target, name in self.product["images"].items()
            },
        }

    def parse(self):
        return catalog.read_index(self.repo, self.tag, self.index, self.pin)

    def test_repositories_match_the_suite(self):
        self.assertEqual(len(catalog.PRODUCTS), 18)
        self.assertEqual(sum(len(p["images"]) for p in catalog.PRODUCTS.values()), 73)
        for p in catalog.PRODUCTS.values():
            self.assertTrue(
                (catalog.ROOT / "assets" / "marks" / (p["chart"] + ".png")).is_file()
            )
        self.assertEqual(
            catalog.PRODUCTS["ahanroba"]["images"]["core"], "ahanroba/resana-core"
        )

    def test_latest_stable_is_numeric_and_scoped_to_each_product(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            for target in [
                "tik/v1.3.0-rc.1",
                "tik/v1.2.9",
                "tik/v1.2.10",
                "pazir/v0.1.0",
                "pazir/unpublished",
                "other/v9.0.0",
            ]:
                (root / target).mkdir(parents=True)
            self.assertEqual(
                catalog.select(root), {"tik": "v1.2.10", "pazir": "v0.1.0"}
            )

    def test_distinct_repository_and_chart_names(self):
        result = self.parse()
        self.assertEqual(result["chart"], self.pin)
        self.assertEqual(
            result["images"]["portal"], "ghcr.io/resana-ai/pazir/portal@" + self.digest
        )
        self.assertEqual(result["revision"], self.commit)
        self.assertEqual(result["tag"], self.tag)

    def test_incomplete_release_is_not_indexed(self):
        del self.index["images"]["portal"]
        with self.assertRaises(ValueError):
            self.parse()

    def test_checks_the_result_of_every_build(self):
        for field, value in (
            ("revision", "0" * 40),
            ("digest", "latest"),
            ("target", "other"),
            ("repository", "ghcr.io/example/api"),
            ("preview", True),
            ("version", "1.0.11"),
        ):
            with self.subTest(field):
                original = self.index["images"]["api"][field]
                self.index["images"]["api"][field] = value
                with self.assertRaises(ValueError):
                    self.parse()
                self.index["images"]["api"][field] = original

    def test_ignores_no_drift_in_the_package(self):
        for key, value in (
            ("preview", True),
            ("revision", "main"),
            ("version", "1.0.11"),
            ("chart", "pazir"),
            ("workloads", 0),
        ):
            with self.subTest(key):
                orig = self.index[key]
                self.index[key] = value
                with self.assertRaises(ValueError):
                    self.parse()
                self.index[key] = orig
        self.pin = self.pin.replace("pazira", "pazir")
        with self.assertRaises(ValueError):
            self.parse()

    def test_no_partial_snapshot_can_replace_a_later_or_additional_release(self):
        old = {self.repo: self.parse()}
        catalog.reconcile(old, json.loads(json.dumps(old)))
        for new in (
            {},
            {self.repo: {**self.parse(), "tag": "v1.0.11"}},
            {self.repo: {**self.parse(), "revision": "3" * 40}},
        ):
            with self.assertRaises(ValueError):
                catalog.reconcile(old, new)

    def test_does_not_accept_a_duplicate_or_invalid_checksum_line(self):
        valid = f"{'b' * 64}  images.json\n"
        self.assertEqual(catalog.entries(valid), {"images.json": "b" * 64})
        for value in (
            "",
            valid * 2,
            valid.replace("images", "../images"),
            valid.upper(),
            "bad",
        ):
            with self.assertRaises(ValueError):
                catalog.entries(value)

    def test_public_guide_points_to_signed_assets_without_inventing_availability(self):
        body = catalog.render({self.repo: self.parse()})
        self.assertIn("ghcr.io/resana-ai/charts/pazira", body)
        self.assertIn("https://github.com/resana-ai/pazir/releases/tag/v1.0.12", body)
        self.assertIn(
            "https://github.com/resana-ai/pazir/releases/download/v1.0.12/images.json",
            body,
        )
        self.assertNotIn("https://github.com/resana-ai/vitrin/releases/tag/", body)
        self.assertNotIn("latest", body.lower())


if __name__ == "__main__":
    unittest.main()

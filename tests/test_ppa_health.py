import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ppa_health import binary_health, CORE


class PpaHealthTests(unittest.TestCase):
    def setUp(self):
        self.source = {"status": "Published", "date_published": "2026-12-01T00:00:00Z",
                       "source_package_version": "7:9.1-3.10~noble"}
        self.now = datetime(2026, 12, 3, tzinfo=timezone.utc)

    def binary(self, arch, status="Published", name="ffmpeg"):
        return {"binary_package_name": name, "binary_package_version": self.source["source_package_version"],
                "status": status, "distro_arch_series_link": f"https://api.launchpad.net/devel/ubuntu/noble/{arch}"}

    def core_binaries(self, arch):
        return [self.binary(arch, name=p + "63" if p.startswith("lib") else p) for p in CORE]

    @patch("ppa_health.source_collection")
    def test_build_success_is_not_publication(self, collection):
        collection.side_effect = [[{"arch_tag": "arm64", "buildstate": "Successfully built"}], []]
        self.assertEqual(binary_health(self.source, {"arm64"}, now=self.now)[0], "failed")

    @patch("ppa_health.source_collection")
    def test_current_binary_and_pending_duplicate(self, collection):
        collection.side_effect = [[{"arch_tag": "arm64", "buildstate": "Successfully built"}],
                                  self.core_binaries("arm64") + [self.binary("arm64", "Pending")]]
        self.assertEqual(binary_health(self.source, {"arm64"}, now=self.now)[0], "ready")

    @patch("ppa_health.source_collection")
    def test_pending_build(self, collection):
        collection.side_effect = [[{"arch_tag": "arm64", "buildstate": "Currently building"}], []]
        self.assertEqual(binary_health(self.source, {"arm64"}, now=self.now)[0], "pending")

    @patch("ppa_health.source_collection")
    def test_enabled_arch_missing(self, collection):
        collection.side_effect = [[{"arch_tag": "amd64", "buildstate": "Successfully built"}],
                                  self.core_binaries("amd64")]
        self.assertEqual(binary_health(self.source, {"amd64", "arm64"}, now=self.now)[0], "failed")

    @patch("ppa_health.source_collection")
    def test_explicit_build_failure(self, collection):
        collection.side_effect = [[{"arch_tag": "arm64", "buildstate": "Dependency wait"}], []]
        self.assertEqual(binary_health(self.source, {"arm64"}, now=self.now)[0], "failed")

    @patch("ppa_health.source_collection")
    def test_newly_published_source_grace(self, collection):
        collection.side_effect = [[], []]
        now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        self.assertEqual(binary_health(self.source, {"arm64"}, now=now)[0], "pending")

    @patch("ppa_health.source_collection")
    def test_failed_arch_does_not_hide_pending_build(self, collection):
        collection.side_effect = [
            [{"arch_tag": "amd64", "buildstate": "Failed to build"},
             {"arch_tag": "arm64", "buildstate": "Currently building"}], []]
        state, messages = binary_health(self.source, {"amd64", "arm64"}, now=self.now)
        self.assertEqual(state, "pending_failed")
        self.assertTrue(any("amd64: Failed to build" in msg for msg in messages))
        self.assertTrue(any("arm64: Currently building" in msg for msg in messages))

    @patch("ppa_health.source_collection")
    def test_cli_alone_does_not_count_as_complete_publication(self, collection):
        collection.side_effect = [[{"arch_tag": "arm64", "buildstate": "Successfully built"}],
                                  [self.binary("arm64")]]
        status, messages = binary_health(self.source, {"arm64"}, now=self.now)
        self.assertEqual(status, "failed")
        self.assertIn("libavcodec", messages[0])
        self.assertIn("ffplay", messages[0])

    @patch("ppa_health.source_collection")
    def test_variant_and_base_publications_are_distinct(self, collection):
        collection.side_effect = [[{"arch_tag": "amd64", "buildstate": "Successfully built"},
                                   {"arch_tag": "amd64v3", "buildstate": "Successfully built"}],
                                  self.core_binaries("amd64")]
        status, messages = binary_health(self.source, {"amd64", "amd64v3"}, now=self.now)
        self.assertEqual(status, "failed")
        self.assertTrue(any("amd64v3:" in msg and "missing" in msg for msg in messages))
        self.assertTrue(any("amd64:" in msg and "published" in msg for msg in messages))

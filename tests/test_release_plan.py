import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_plan import package_base, debian_source_version, compare_versions
from package_version import ubuntu_version
from needs_release import pages_decision, ppa_suite_decision


@unittest.skipUnless(shutil.which("dpkg"), "requires actual Debian version comparator")
class ReleasePlanTests(unittest.TestCase):
    def test_debian_revision_triggers_update(self):
        base = package_base("7:9.1-3", "9.1")
        self.assertEqual(base, "7:9.1-3")
        self.assertGreater(compare_versions(
            ubuntu_version(base, "noble", 2), "7:9.1-0.1~noble"), 0)

    def test_donor_revision_is_not_lost(self):
        old = ubuntu_version(package_base("7:9.0.2-6", "9.1"), "noble", 2)
        new = ubuntu_version(package_base("7:9.0.2-7", "9.1"), "noble", 2)
        official = ubuntu_version(package_base("7:9.1-1", "9.1"), "noble", 2)
        self.assertGreater(compare_versions(new, old), 0)
        self.assertGreater(compare_versions(official, new), 0)
        self.assertGreater(compare_versions(old, "7:9.1-0.1~noble"), 0)

    def test_reject_debian_ahead(self):
        with self.assertRaises(ValueError):
            package_base("7:9.2-1", "9.1")

    @patch("release_plan.subprocess.check_output")
    def test_newest_signed_source_record(self, command):
        command.return_value = ("Package: ffmpeg\nVersion: 7:9.1-2\n\n"
                                "Package: ffmpeg\nVersion: 7:9.1-10\n\n"
                                "Package: unrelated\nVersion: 99:99.1-1\n")
        self.assertEqual(debian_source_version(), "7:9.1-10")

    @patch("needs_release.get_pages_versions")
    def test_missing_arm64_triggers_update(self, versions):
        versions.side_effect = lambda series, arch: (
            [] if series == "noble" and arch == "arm64"
            else [f"7:9.1-3.10~{series}"])
        self.assertTrue(pages_decision("7:9.1-3", 10))
        self.assertEqual(versions.call_count, 6)

    @patch("needs_release.get_pages_versions")
    def test_same_candidate_no_rebuild(self, versions):
        versions.side_effect = lambda series, arch: [f"7:9.1-3.10~{series}"]
        self.assertFalse(pages_decision("7:9.1-3", 10))
        self.assertTrue(pages_decision("7:9.1-3", 12))

    def test_historical_version_is_not_active_or_reusable(self):
        candidate = "7:9.1-3.10~noble"
        repair = "7:9.1-3.11~noble"
        self.assertEqual(ppa_suite_decision(candidate, repair, [
            {"source_package_version": candidate, "status": "Superseded"}
        ], {"amd64"}), (True, True, True))

    @patch("needs_release.binary_health", return_value=("failed", ["arm64 failed"]))
    def test_failed_ppa_build_only_one_recovery(self, health):
        candidate = "7:9.1-3.10~noble"
        repair = "7:9.1-3.11~noble"
        self.assertEqual(ppa_suite_decision(candidate, repair, [
            {"source_package_version": candidate, "status": "Published"}
        ], {"arm64"}), (True, True, True))
        self.assertEqual(ppa_suite_decision(candidate, repair, [
            {"source_package_version": repair, "status": "Published"}
        ], {"arm64"}), (False, False, False))

    @patch("needs_release.binary_health", return_value=("pending", ["arm64 building"]))
    def test_pending_never_reuploads(self, health):
        candidate = "7:9.1-3.10~noble"
        self.assertEqual(ppa_suite_decision(candidate, "7:9.1-3.11~noble", [
            {"source_package_version": candidate, "status": "Pending"}
        ], {"arm64"}), (False, False, True))

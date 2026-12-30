import sys
import shutil
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ubuntu_watch import fingerprint, published_source
from ubuntu_security_watch import recent_advisories
from needs_release import select_channel_revision, ordering_base, ppa_decision
from combine_release import combine
from package_version import ubuntu_version
from release_plan import compare_versions


class UbuntuWatchTests(unittest.TestCase):
    def snapshot(self, ffmpeg="7:6.1.1-3ubuntu1", x264="2:0.164-1ubuntu1",
                 debhelper="13.31ubuntu1"):
        return {"noble": {name: {"version": version, "pockets": ["Updates"]}
                          for name, version in (("ffmpeg", ffmpeg), ("x264", x264),
                                                ("debhelper", debhelper))}}

    def test_ffmpeg_ubuntu_revision_triggers(self):
        self.assertNotEqual(fingerprint(self.snapshot(), "8"),
                            fingerprint(self.snapshot(ffmpeg="7:6.1.1-3ubuntu2"), "8"))

    def test_dynamic_library_revision_does_not_trigger(self):
        self.assertEqual(fingerprint(self.snapshot(), "8"),
                         fingerprint(self.snapshot(x264="2:0.164-1ubuntu2"), "8"))

    def test_dynamic_library_upstream_update_triggers(self):
        self.assertNotEqual(fingerprint(self.snapshot(), "8"),
                            fingerprint(self.snapshot(x264="2:0.165-1ubuntu1"), "8"))

    def test_native_build_tool_revision_triggers(self):
        self.assertNotEqual(fingerprint(self.snapshot(), "8"),
                            fingerprint(self.snapshot(debhelper="13.31ubuntu2"), "8"))

    def test_packaging_generation_changes_marker(self):
        self.assertNotEqual(fingerprint(self.snapshot(), "8"), fingerprint(self.snapshot(), "9"))

    @patch("ubuntu_watch.newest", side_effect=lambda values: max(values, default=None))
    @patch("ubuntu_watch.collection")
    def test_ignores_proposed_and_superseded(self, collection, newest):
        collection.return_value = [
            {"source_package_version": "7:6.1-1", "status": "Published", "pocket": "Security"},
            {"source_package_version": "7:6.2-1", "status": "Published", "pocket": "Proposed"},
            {"source_package_version": "7:6.3-1", "status": "Superseded", "pocket": "Updates"},
        ]
        self.assertEqual(published_source("noble", "ffmpeg"),
                         {"version": "7:6.1-1", "pockets": ["Security"]})

    @patch("ubuntu_watch.collection", return_value=[])
    def test_missing_ubuntu_ffmpeg_is_error(self, collection):
        with self.assertRaises(RuntimeError):
            published_source("noble", "ffmpeg")

    def test_revision_marker_and_upgrade_generation(self):
        base, old, new = "7:9.1-3", "aaaaaaaaaaaa", "000000000000"
        versions = {"noble": [ubuntu_version(base, "noble", 400, old)]}
        rev, repair = select_channel_revision(base, 30, new, versions, recovery=True)
        self.assertEqual((rev, repair), (402, 403))
        self.assertEqual(ubuntu_version(base, "noble", rev, new),
                         "7:9.1-3+zppa402+u000000000000~noble")

    @unittest.skipUnless(shutil.which("dpkg"), "requires actual Debian version comparator")
    def test_fingerprint_upgrade_order(self):
        before = ubuntu_version("7:9.1-3", "noble", 400, "ffffffffffff")
        after = ubuntu_version("7:9.1-3", "noble", 402, "000000000000")
        self.assertGreater(compare_versions(after, before), 0)
        self.assertGreater(compare_versions("7:9.1-4.1~noble", after), 0)

    def test_same_fingerprint_no_new_generation(self):
        base, token = "7:9.1-3", "aaaaaaaaaaaa"
        versions = {"noble": [ubuntu_version(base, "noble", 402, token),
                              ubuntu_version(base, "noble", 403, token)]}
        self.assertEqual(select_channel_revision(base, 30, token, versions, recovery=True),
                         (402, 403))
        self.assertEqual(select_channel_revision(base, 30, token, versions), (403, 403))

    def test_partially_published_fingerprint_reuses_generation(self):
        base, token = "7:9.1-3", "aaaaaaaaaaaa"
        versions = {"noble": [ubuntu_version(base, "noble", 402, token)],
                    "resolute": [ubuntu_version(base, "resolute", 400, "000000000000")]}
        self.assertEqual(select_channel_revision(base, 30, token, versions), (402, 403))

    def test_legacy_revision_migration(self):
        base = "7:9.1-3"
        legacy = "7:9.1-3.400~noble"
        token = "aaaaaaaaaaaa"
        anchor = ordering_base(base, {"noble": [legacy]})
        self.assertEqual(anchor, "7:9.1-3.400")
        published = ubuntu_version(anchor, "noble", 30, token)
        self.assertGreater(compare_versions(published, legacy), 0)
        self.assertEqual(ordering_base("7:9.1-3.1", {"noble": [published]}), anchor)
        self.assertEqual(ordering_base("7:9.1-4", {"noble": [published]}), "7:9.1-4")
        self.assertEqual(select_channel_revision(anchor, 30, token,
                         {"noble": [published]}, recovery=True), (30, 31))
        self.assertEqual(select_channel_revision(anchor, 30, "bbbbbbbbbbbb",
                         {"noble": [published]}, recovery=True), (32, 33))

    def test_odd_manual_minimum_reserves_recovery(self):
        base, token = "7:9.1-3", "aaaaaaaaaaaa"
        self.assertEqual(select_channel_revision(base, 101, token, {}, recovery=True),
                         (102, 103))
        self.assertEqual(select_channel_revision(base, 101, token,
                         {"noble": [ubuntu_version(base, "noble", 103, token)]},
                         recovery=True), (102, 103))

    @patch("needs_release.enabled_arches", return_value={"amd64", "arm64"})
    @patch("needs_release.binary_health", side_effect=[("failed", []), ("healthy", [])])
    def test_targeted_ppa_recovery_and_new_suite(self, health, arches):
        base, token = "7:9.1-3", "aaaaaaaaaaaa"
        records = {series: [{"source_package_version": ubuntu_version(base, series, 102, token),
                             "status": "Published"}] for series in ("noble", "resolute")}
        records["stonking"] = []
        targets, recoveries, revisions, healthy = ppa_decision(
            base, dict.fromkeys(records, (102, 103)), token, records)
        self.assertEqual(targets, ["noble", "stonking"])
        self.assertEqual(recoveries, ["noble"])
        self.assertEqual(revisions, {"noble": 103, "resolute": 102, "stonking": 102})
        self.assertTrue(healthy)
        ppa = {"base": base, "revisions": revisions, "targets": targets, "recoveries": recoveries}
        pages = {"base": base, "revisions": dict.fromkeys(records, 103)}
        decision = combine(base, 100, pages, ppa)
        self.assertEqual(decision["ppa_targets"], targets)
        self.assertEqual(decision["revisions"], {"noble": 103, "resolute": 103, "stonking": 104})
        self.assertEqual(combine(base, 100, pages, ppa, force=True)["ppa_targets"], list(records))
        self.assertEqual(combine(base, 100, pages, None)["ppa_targets"], [])

    def test_invalid_fingerprint_rejected(self):
        with self.assertRaises(ValueError):
            ubuntu_version("7:9.1-3", "noble", 42, "not-valid")

    def test_recent_osv_records_filtered(self):
        now = datetime(2026, 12, 30, tzinfo=timezone.utc)
        records = [
            {"id": "USN-9999-1", "modified": "2026-12-29T00:00:00Z"},
            {"id": "UBUNTU-CVE-2026-1234", "modified": "2026-12-15T00:00:00Z"},
            {"id": "USN-1234-1", "modified": "2026-10-15T00:00:00Z"},
            {"id": "USN-1234-2", "modified": "2026-12-20T00:00:00Z", "withdrawn": "2026-12-21"},
            {"id": "untrusted", "modified": "2026-12-20T00:00:00Z"},
        ]
        self.assertEqual(recent_advisories(records, now),
                         [("USN-9999-1", "2026-12-29"), ("UBUNTU-CVE-2026-1234", "2026-12-15")])

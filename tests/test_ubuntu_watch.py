import sys
import shutil
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.error import URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ubuntu_watch import fingerprint, published_source, scan, apt_snapshot, source_records, SERIES, COMPONENTS
from ubuntu_security_watch import recent_advisories
from needs_release import select_channel_revision, ppa_decision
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
        rev, repair = select_channel_revision(base, 30, new, versions, recovery=True, fingerprints={versions["noble"][0]: old})
        self.assertEqual((rev, repair), (402, 403))
        self.assertEqual(ubuntu_version(base, "noble", rev, new),
                         "7:9.1-3+r402~noble")

    @unittest.skipUnless(shutil.which("dpkg"), "requires actual Debian version comparator")
    def test_fingerprint_upgrade_order(self):
        before = ubuntu_version("7:9.1-3", "noble", 400, "ffffffffffff")
        after = ubuntu_version("7:9.1-3", "noble", 402, "000000000000")
        self.assertGreater(compare_versions(after, before), 0)
        self.assertGreater(compare_versions(ubuntu_version("7:9.1-4.1", "noble", 2), after), 0)

    def test_same_fingerprint_no_new_generation(self):
        base, token = "7:9.1-3", "aaaaaaaaaaaa"
        versions = {"noble": [ubuntu_version(base, "noble", 402, token),
                              ubuntu_version(base, "noble", 403, token)]}
        self.assertEqual(select_channel_revision(base, 30, token, versions, recovery=True, fingerprints=dict.fromkeys(versions["noble"], token)),
                         (402, 403))
        self.assertEqual(select_channel_revision(base, 30, token, versions, fingerprints=dict.fromkeys(versions["noble"], token)), (403, 403))

    def test_partially_published_fingerprint_reuses_generation(self):
        base, token = "7:9.1-3", "aaaaaaaaaaaa"
        versions = {"noble": [ubuntu_version(base, "noble", 402, token)],
                    "resolute": [ubuntu_version(base, "resolute", 400, "000000000000")]}
        self.assertEqual(select_channel_revision(base, 30, token, versions, fingerprints={versions["noble"][0]: token, versions["resolute"][0]: "000000000000"}), (402, 403))

    def test_legacy_revision_migration(self):
        base = "7:9.1-3"
        legacy = "7:9.1-3.400~noble"
        token = "aaaaaaaaaaaa"
        published = ubuntu_version(base, "noble", 30, token)
        self.assertLess(compare_versions(published, legacy), 0)
        self.assertEqual(select_channel_revision(base, 30, token,
                         {"noble": [legacy]}, recovery=True), (30, 31))
        self.assertEqual(select_channel_revision(base, 30, token,
                         {"noble": [published]}, recovery=True,
                         fingerprints={published: token}), (30, 31))
        self.assertEqual(select_channel_revision(base, 30, "bbbbbbbbbbbb",
                         {"noble": [published]}, recovery=True,
                         fingerprints={published: token}), (32, 33))

    def test_odd_manual_minimum_reserves_recovery(self):
        base, token = "7:9.1-3", "aaaaaaaaaaaa"
        self.assertEqual(select_channel_revision(base, 101, token, {}, recovery=True),
                         (102, 103))
        self.assertEqual(select_channel_revision(base, 101, token,
                         {"noble": [ubuntu_version(base, "noble", 103, token)]},
                         recovery=True, fingerprints={ubuntu_version(base, "noble", 103): token}), (102, 103))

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

    def test_force_preserves_a_recovery_slot_for_new_uploads(self):
        base = "7:9.1-3"
        ppa = {"base": base, "revisions": {"noble": 100, "resolute": 103, "stonking": 100},
               "targets": [], "recoveries": []}
        pages = {"base": base, "revisions": {"noble": 103, "resolute": 103, "stonking": 100}}
        result = combine(base, 100, pages, ppa, force=True)
        self.assertEqual(result["revisions"], {"noble": 104, "resolute": 103, "stonking": 100})
        self.assertEqual(result["ppa_targets"], list(SERIES))
        self.assertEqual(combine(base, 100, pages, ppa)["ppa_targets"], [])
        pages["base"] = "7:9.1-3.1"
        self.assertEqual(combine(base, 100, pages, ppa, force=True)["revisions"]["resolute"], 104)

    @patch("ubuntu_watch.apt_snapshot")
    @patch("ubuntu_watch.launchpad_snapshot", side_effect=URLError("unavailable"))
    def test_launchpad_outage_uses_identical_fingerprint(self, launchpad, apt):
        apt.return_value = self.snapshot()
        token, state = scan("10:9.1:7:9.1-3")
        self.assertEqual(state, self.snapshot())
        self.assertEqual(token, fingerprint(self.snapshot(), "10:9.1:7:9.1-3"))
        apt.assert_called_once()
        apt.side_effect = RuntimeError("no verified indexes")
        with self.assertRaises(RuntimeError):
            scan("10:9.1:7:9.1-3")

    def test_source_index_parser(self):
        data = ["Package: ffmpeg", "Version: 7:6.1.1-3ubuntu1", "Files:", " something",
                "", "Package: unrelated", "Version: 99", "", "Package: x264", "Version: 2:0.164-1"]
        self.assertEqual(list(source_records(data)),
                         [("ffmpeg", "7:6.1.1-3ubuntu1"), ("x264", "2:0.164-1")])
        with self.assertRaises(ValueError):
            list(source_records(["Package: ffmpeg", "Version: invalid"]))

    @patch("ubuntu_watch.UBUNTU_KEYRING")
    @patch("ubuntu_watch.subprocess")
    def test_apt_snapshot_requires_all_signed_indexes(self, process, keyring):
        command, update = process.check_output, process.run
        keyring.is_file.return_value = True
        keyring.__str__.return_value = "/verified/keyring.gpg"
        omit = False

        def response(args, **kwargs):
            if args[0] == "apt-get":
                lists = Path(next(arg.split("=", 1)[1] for arg in args
                                  if arg.startswith("Dir::State::lists=")))
                suite = Path(next(arg.split("=", 1)[1] for arg in args
                                  if arg.startswith("Dir::Etc::sourcelist="))).read_text().split()[3]
                rows = []
                for pocket in (suite, suite + "-updates", suite + "-security"):
                    for component in COMPONENTS:
                        if omit and component == "universe":
                            continue
                        path = lists / f"{pocket}_{component}"
                        path.touch()
                        rows.append(f"{path}|{pocket}|{component}")
                return "\n".join(rows)
            version = "7:6.1-2" if "-security_" in args[-1] else "7:6.1-1"
            return f"Package: ffmpeg\nVersion: {version}\n\n"

        command.side_effect = response
        snapshot = apt_snapshot()
        self.assertEqual(set(snapshot), set(SERIES))
        for series in SERIES:
            self.assertEqual(snapshot[series]["ffmpeg"], {"version": "7:6.1-2", "pockets": ["Security"]})
            self.assertIsNone(snapshot[series]["x264"])
        for args, kwargs in update.call_args_list:
            self.assertIn("APT::Update::Error-Mode=any", args[0])
            self.assertIn("Acquire::AllowInsecureRepositories=false", args[0])
            self.assertTrue(kwargs["check"])
        omit = True
        with self.assertRaisesRegex(RuntimeError, "Incomplete signed Ubuntu source indexes"):
            apt_snapshot()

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

import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_metadata import FIELD, add_metadata, source_metadata
from needs_release import latest_source_fingerprints, source_fingerprint

TOKEN = "aaaaaaaaaaaa"
VERSION = "7:9.1-3+r110~noble"
DSC = f"Source: ffmpeg\nVersion: {VERSION}\n{FIELD}: {TOKEN}\n"


class ReleaseMetadataTests(unittest.TestCase):
    def test_control_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            control = Path(tmp) / "control"
            control.write_text("Source: ffmpeg\n\nPackage: ffmpeg\nArchitecture: any\n\nPackage: ffplay\n")
            add_metadata(control, TOKEN)
            self.assertIn(f"XS-{FIELD}: {TOKEN}", control.read_text())
            self.assertIn(f"XB-{FIELD}: {TOKEN}", control.read_text())
            self.assertEqual(control.read_text().count(TOKEN), 2)

    def test_dsc_metadata_requires_matching_version_and_token(self):
        self.assertEqual(source_metadata(DSC, VERSION), TOKEN)
        for text, version in ((DSC, "7:9.1-3+r111~noble"), (DSC.replace(TOKEN, "bogus"), VERSION)):
            with self.assertRaises(ValueError):
                source_metadata(text, version)

    @patch("needs_release.urlopen")
    def test_fetch_exact_dsc(self, open_url):
        dsc_url = "https://launchpadlibrarian.net/123/ffmpeg_9.1-3+r110~noble.dsc"
        api_response = io.BytesIO(json.dumps([dsc_url]).encode())
        dsc_response = io.BytesIO(DSC.encode())
        dsc_response.geturl = lambda: dsc_url
        open_url.side_effect = [api_response, dsc_response]
        record = {"source_package_version": VERSION,
                  "self_link": "https://api.launchpad.net/devel/source", "status": "Published"}
        self.assertEqual(source_fingerprint(record), TOKEN)
        self.assertIn("ws.op=sourceFileUrls", open_url.call_args_list[0].args[0].full_url)

    @patch("needs_release.source_fingerprint")
    def test_legacy_or_removed_records_do_not_require_dsc(self, fetch):
        records = [{"source_package_version": "7:9.1-3+zppa110~noble", "status": "Deleted"},
                   {"source_package_version": VERSION, "status": "Deleted"}]
        self.assertEqual(latest_source_fingerprints("7:9.1-3", "noble", records), {})
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()

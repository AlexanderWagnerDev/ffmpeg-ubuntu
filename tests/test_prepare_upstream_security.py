"""Verify upstream source signatures against only the pinned FFmpeg key."""

import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
PREPARE = ROOT / "scripts/prepare-upstream.sh"
TOOLS_AVAILABLE = os.name != "nt" and all(
    shutil.which(tool) for tool in ("bash", "gpg", "gpgv", "tar", "realpath")
)


@unittest.skipUnless(TOOLS_AVAILABLE, "requires bash, tar, gpg and gpgv")
class PrepareUpstreamVerificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name)
        cls.gnupg_home = cls.base / "gnupg"
        cls.gnupg_home.mkdir(mode=0o700)
        cls.gpg_env = {**os.environ, "GNUPGHOME": str(cls.gnupg_home)}
        cls.expected_fpr = cls._create_key("Expected <expected@example.org>")
        cls.attacker_fpr = cls._create_key("Attacker <attacker@example.org>")
        cls.key_bundle = cls.base / "ffmpeg-devel.asc"
        cls.key_bundle.write_bytes(
            subprocess.run(
                ["gpg", "--batch", "--export", cls.expected_fpr, cls.attacker_fpr],
                env=cls.gpg_env, check=True, capture_output=True,
            ).stdout
        )
        source_dir = cls.base / "ffmpeg-9.1"
        source_dir.mkdir()
        (source_dir / "Changelog").write_text("version 9.1:\n- test\n", encoding="utf-8")
        cls.source_tar = cls.base / "ffmpeg-9.1.tar.xz"
        with tarfile.open(cls.source_tar, "w:xz") as archive:
            archive.add(source_dir, arcname="ffmpeg-9.1")
        cls.debian_source = cls.base / "debian-source"
        (cls.debian_source / "debian").mkdir(parents=True)
        (cls.debian_source / "debian" / "changelog").write_text("dummy\n", encoding="utf-8")
        cls.bin_dir = cls.base / "bin"
        cls.bin_dir.mkdir()
        curl = cls.bin_dir / "curl"
        curl.write_text(textwrap.dedent("""\
            #!/usr/bin/env bash
            set -euo pipefail
            url=""
            out=""
            while [[ $# -gt 0 ]]; do
              case "$1" in
                --output) out="$2"; shift 2 ;;
                --retry) shift 2 ;;
                --*) shift ;;
                *) url="$1"; shift ;;
              esac
            done
            case "$url" in
              */ffmpeg-devel.asc) cp "$FIXTURE_BUNDLE" "$out" ;;
              *.tar.xz.asc) cp "$FIXTURE_SIG" "$out" ;;
              *.tar.xz) cp "$FIXTURE_TAR" "$out" ;;
              *) echo "unexpected URL: $url" >&2; exit 2 ;;
            esac
            """), encoding="utf-8")
        curl.chmod(0o755)
        for unused in ("patch", "dpkg-parsechangelog"):
            stub = cls.bin_dir / unused
            stub.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            stub.chmod(0o755)
        cls.script = cls.base / "prepare-upstream.sh"
        cls.script.write_text(
            PREPARE.read_text(encoding="utf-8").replace(
                "FCF986EA15E6E293A5644F10B4322F04D67658D8", cls.expected_fpr
            ),
            encoding="utf-8",
        )

    @classmethod
    def _gpg(cls, *args):
        return subprocess.run(
            ["gpg", *args], env=cls.gpg_env, check=True, capture_output=True, text=True
        )

    @classmethod
    def _create_key(cls, user_id):
        cls._gpg(
            "--batch", "--pinentry-mode", "loopback", "--passphrase", "",
            "--quick-generate-key", user_id, "rsa2048", "sign", "0",
        )
        listing = cls._gpg("--batch", "--with-colons", "--list-keys", user_id)
        return next(
            line.split(":")[9]
            for line in listing.stdout.splitlines()
            if line.startswith("fpr:")
        )

    def _sign(self, fingerprint, output):
        self._gpg(
            "--batch", "--pinentry-mode", "loopback", "--passphrase", "",
            "--local-user", fingerprint, "--detach-sign",
            "--output", str(output), str(self.source_tar),
        )

    def _prepare(self, signature):
        work = Path(tempfile.mkdtemp(dir=self.base))
        env = {
            **os.environ,
            "PATH": f"{self.bin_dir}:{os.environ['PATH']}",
            "FIXTURE_BUNDLE": str(self.key_bundle),
            "FIXTURE_SIG": str(signature),
            "FIXTURE_TAR": str(self.source_tar),
        }
        return subprocess.run(
            ["bash", str(self.script), str(work), str(self.debian_source), "9.1"],
            env=env, capture_output=True, text=True,
        )

    def test_signature_from_extra_key_in_bundle_is_rejected(self):
        signature = self.base / "attacker.asc"
        self._sign(self.attacker_fpr, signature)
        result = self._prepare(signature)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_signature_from_pinned_key_is_accepted(self):
        signature = self.base / "expected.asc"
        self._sign(self.expected_fpr, signature)
        result = self._prepare(signature)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Verified signed FFmpeg upstream", result.stdout)


if __name__ == "__main__":
    unittest.main()

import importlib.util
import pathlib
import subprocess
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "package_version.py"
SPEC = importlib.util.spec_from_file_location("package_version", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class PackageVersionTests(unittest.TestCase):
    def test_resolute_version(self):
        self.assertEqual(
            MODULE.ubuntu_version("7:9.0.2-6", "resolute", 1),
            "7:9.0.2-6+r1~resolute",
        )

    def test_supported_series(self):
        self.assertEqual(MODULE.ubuntu_version("7:9.0.2-6", "noble", 3),
                         "7:9.0.2-6+r3~noble")
        self.assertEqual(MODULE.ubuntu_version("7:9.0.2-6", "resolute", 2),
                         "7:9.0.2-6+r2~resolute")
        self.assertEqual(MODULE.ubuntu_version("7:9.0.2-6", "stonking", 3),
                         "7:9.0.2-6+r3~stonking")
        with self.assertRaises(ValueError):
            MODULE.ubuntu_version("7:9.0.2-6", "jammy", 1)

    def test_rejects_wrong_major(self):
        for version in ("7:8.1-3", "not-a-version"):
            with self.subTest(version=version):
                with self.assertRaises(ValueError):
                    MODULE.ubuntu_version(version, "resolute", 1)

    def test_future_major(self):
        self.assertEqual(MODULE.ubuntu_version("7:10.0-1", "resolute", 2),
                         "7:10.0-1+r2~resolute")

    def test_legacy_ubuntu_suffix_migration(self):
        for series, previous in (
            ("noble", "7:9.0.2-6+ubuntu24.04~ppa1"),
            ("resolute", "7:9.0.2-6+ubuntu26.04~ppa1"),
            ("stonking", "7:9.0.2-6+ubuntu26.10~ppa1"),
        ):
            with self.subTest(series=series):
                current = MODULE.ubuntu_version("7:9.0.2-6", series, 1)
                self.assertTrue(MODULE.legacy_migration_allowed(current, previous))
                self.assertEqual(
                    subprocess.run(
                        ["dpkg", "--compare-versions", current, "lt", previous],
                        check=False,
                    ).returncode,
                    0,
                )

    def test_debian_version_ordering(self):
        before = MODULE.ubuntu_version("7:9.0.2-6", "resolute", 1)
        after = MODULE.ubuntu_version("7:9.0.2-6", "resolute", 2)
        self.assertEqual(
            subprocess.run(
                ["dpkg", "--compare-versions", after, "gt", before],
                check=False,
            ).returncode,
            0,
        )
        self.assertEqual(
            subprocess.run(
                ["dpkg", "--compare-versions", MODULE.ubuntu_version("7:9.0.2-7", "resolute", 1), "gt", after],
                check=False,
            ).returncode,
            0,
        )

    def test_legacy_migration_preserves_epoch_and_base(self):
        old = "7:9.1-3+zppa999+uffffffffffff~resolute"
        new = MODULE.ubuntu_version("7:9.1-3", "resolute", 110, "aaaaaaaaaaaa")
        self.assertEqual(new, "7:9.1-3+r110~resolute")
        self.assertTrue(MODULE.legacy_migration_allowed(new, old))
        self.assertFalse(MODULE.legacy_migration_allowed(new, "7:9.1-4+zppa1~resolute"))
        self.assertFalse(MODULE.legacy_migration_allowed(new, "7:9.1-3+r111~resolute"))
        self.assertEqual(subprocess.run(
            ["dpkg", "--compare-versions", new, "lt", old], check=False
        ).returncode, 0)
        self.assertEqual(MODULE.ubuntu_version("8:10.0-1", "resolute", 2),
                         "8:10.0-1+r2~resolute")

    def test_point_revision_beats_any_previous_generation(self):
        old = MODULE.ubuntu_version("7:9.1-3", "noble", 106, "ffffffffffff")
        new = MODULE.ubuntu_version("7:9.1-3.1", "noble", 2, "000000000000")
        self.assertEqual(subprocess.run(
            ["dpkg", "--compare-versions", new, "gt", old], check=False
        ).returncode, 0)

    def test_rejects_bad_series_and_revision(self):
        with self.assertRaises(ValueError):
            MODULE.ubuntu_version("7:9.0.2-6", "oracular", 1)
        with self.assertRaises(ValueError):
            MODULE.ubuntu_version("7:9.0.2-6", "resolute", 0)


if __name__ == "__main__":
    unittest.main()

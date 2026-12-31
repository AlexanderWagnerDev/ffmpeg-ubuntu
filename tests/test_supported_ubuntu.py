"""Guard the publicly supported Ubuntu suites and six native build targets."""

import importlib.util
import os
import subprocess
import textwrap
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERSION_PATH = ROOT / "scripts/package_version.py"
spec = importlib.util.spec_from_file_location("package_version", VERSION_PATH)
versions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(versions)

sys.path.insert(0, str(ROOT / "scripts"))
from architectures import build_matrices, eligible_arches, SUPPORTED

SERIES = {"noble": "24.04", "resolute": "26.04", "stonking": "26.10"}


class SupportedUbuntuTests(unittest.TestCase):
    def test_supported_release_map(self):
        self.assertEqual(versions.SERIES, SERIES)

    def test_source_workflows_cover_all_three(self):
        for workflow in ("build-source.yml", "prepare-release.yml", "publish-ppa.yml"):
            text = (ROOT / ".github/workflows" / workflow).read_text()
            for suite in SERIES:
                with self.subTest(workflow=workflow, suite=suite):
                    self.assertIn(suite, text)

    def test_native_architecture_matrix(self):
        release = (ROOT / ".github/workflows/build-release.yml").read_text()
        self.assertIn("include: ${{ fromJSON(inputs.targets) }}", release)
        full = build_matrices(True, [], [])
        self.assertEqual({(v["series"], v["arch"]) for v in full["native_matrix"]},
                         {(s, a) for s in SERIES for a in ("amd64", "arm64")})
        self.assertEqual(full["ppa_matrix"], [])
        only = build_matrices(False, ["stonking"], ["amd64", "s390x"])
        self.assertEqual(only["build_suites"], ["stonking"])
        self.assertEqual(len(only["native_matrix"]), 2)
        self.assertEqual({x["arch"] for x in only["ppa_matrix"]}, eligible_arches("stonking") - {"amd64", "arm64"})
        self.assertEqual([x["arch"] for x in only["ppa_matrix"] if x["required"]], ["s390x"])
        noble = build_matrices(False, ["noble"], list(SUPPORTED))
        self.assertNotIn("amd64v3", {x["arch"] for x in noble["ppa_matrix"]})
        self.assertEqual(build_matrices(False, [], []),
                         {"build_suites": [], "native_matrix": [], "ppa_matrix": []})
        binary = (ROOT / ".github/workflows/binary-ci.yml").read_text()
        # Manual runs expand to six native targets; PRs exercise Noble and Stonking.
        for entry in ('["noble","resolute","stonking"]', '["amd64","arm64"]',
                      '["noble","stonking"]', '["amd64"]'):
            with self.subTest(matrix=entry):
                self.assertIn(entry, binary)
        self.assertIn("github.event_name == 'pull_request'", binary)
        self.assertIn("  pull_request:\n    paths:", binary)
        self.assertIn(
            "matrix.arch == 'arm64' && 'ubuntu-26.04-arm' || 'ubuntu-latest'",
            binary,
        )

    def test_container_architecture_policy(self):
        script = ROOT / "scripts/ubuntu-target.sh"
        for arch, platform, abi in (("amd64v3", "linux/amd64", "amd64"),
                                    ("armhf", "linux/arm/v7", "armhf"),
                                    ("riscv64", "linux/riscv64", "riscv64"),
                                    ("ppc64el", "linux/ppc64le", "ppc64el"),
                                    ("s390x", "linux/s390x", "s390x")):
            command = 'source "$1"; printf "%s|%s" "$PLATFORM" "$TARGET_ABI"; bash -n -c "$TARGET_SETUP"'
            result = subprocess.run(["bash", "-ec", command, "_", str(script)],
                                    env={**os.environ, "SERIES": "stonking", "ARCH": arch},
                                    text=True, capture_output=True, check=True)
            self.assertEqual(result.stdout, f"{platform}|{abi}")
        for series, arch in (("noble", "amd64v3"), ("stonking", "i386")):
            result = subprocess.run(["bash", str(script)], env={**os.environ, "SERIES": series, "ARCH": arch},
                                    capture_output=True, check=False)
            self.assertEqual(result.returncode, 2)

    def test_stonking_pull_request_build_covers_source_and_binary(self):
        text = (ROOT / ".github/workflows/binary-ci.yml").read_text()
        required = (
            "Build Ubuntu source",
            "Verify package source",
            "Verify Ubuntu build dependencies",
            "Compile native FFmpeg packages",
            "Install and smoke-test FFmpeg",
        )
        positions = [text.index(step) for step in required]
        self.assertEqual(positions, sorted(positions))

    def test_only_pipeline_has_a_release_schedule(self):
        workflows = ROOT / ".github/workflows"
        # Markdown formatting is scheduled maintenance, not a package release.
        maintenance_workflows = {"format-markdown.yml"}
        scheduled = {
            path.name
            for pattern in ("*.yml", "*.yaml")
            for path in workflows.glob(pattern)
            if path.name not in maintenance_workflows
            and "  schedule:" in path.read_text()
        }
        self.assertEqual(scheduled, {"release-pipeline.yml"})

    def test_release_schedule_and_push_triggers(self):
        pipeline = (ROOT / ".github/workflows/release-pipeline.yml").read_text()
        self.assertIn("cron: '17 */6 * * *'", pipeline)
        self.assertIn("  push:\n    branches: [main]\n    paths:", pipeline)
        self.assertIn("'scripts/**'", pipeline)

    def test_release_steps_are_reusable_and_ordered(self):
        workflows = ROOT / ".github/workflows"
        pipeline = (workflows / "release-pipeline.yml").read_text()
        self.assertIn("  workflow_dispatch:", pipeline)
        self.assertIn("    needs: check", pipeline)
        self.assertEqual(pipeline.count("    needs: [check, build]"), 1)
        self.assertIn("    needs: [check, build, ppa-preflight]", pipeline)
        self.assertEqual(pipeline.count("    needs: [check, prepare]"), 2)
        for workflow in (
            "check-release.yml",
            "build-release.yml",
            "prepare-release.yml",
            "validate-ppa.yml",
            "pages-apt.yml",
            "publish-ppa.yml",
        ):
            with self.subTest(workflow=workflow):
                text = (workflows / workflow).read_text()
                self.assertIn("  workflow_call:", text)
                self.assertIn(f"uses: ./.github/workflows/{workflow}", pipeline)

    def test_channel_check_failures_do_not_block_other_channel(self):
        workflows = ROOT / ".github/workflows"
        checker = (workflows / "check-release.yml").read_text()
        pipeline = (workflows / "release-pipeline.yml").read_text()
        # Guard each individual check rather than a global step count.
        for step in ("pages", "ppa", "security"):
            self.assertIn(f"        id: {step}\n        continue-on-error: true", checker)
        self.assertIn("steps.pages.outcome", checker)
        self.assertIn("steps.ppa.outcome", checker)
        self.assertIn("steps.security.outcome", checker)
        self.assertIn("  check-health:", pipeline)
        self.assertIn("needs.check.outputs.pages_check", pipeline)
        self.assertIn("needs.check.outputs.ppa_check", pipeline)
        self.assertIn("needs.check.outputs.security_check", pipeline)

    def test_pages_downgrades_are_checked_before_deployment(self):
        text = (ROOT / ".github/workflows/pages-apt.yml").read_text()
        self.assertIn("check_pages_downgrade.py --site site", text)
        self.assertIn("if: steps.version-guard.outputs.deploy == 'true'", text)
        self.assertIn("if: needs.sign.outputs.deploy == 'true'", text)

    def test_retired_release_is_not_configured(self):
        paths = (
            list((ROOT / "scripts").glob("*.sh")) +
            list((ROOT / "scripts").glob("*.py")) +
            list((ROOT / ".github/workflows").glob("*.yml")) +
            [ROOT / "README.md", ROOT / "docs/INSTALLATION.md"]
        )
        for path in paths:
            text = path.read_text()
            with self.subTest(path=str(path.relative_to(ROOT))):
                self.assertNotIn("jammy", text)
                self.assertNotIn("22.04", text)


class ReleaseHealthTests(unittest.TestCase):
    def run_health(self, **overrides):
        text = (ROOT / ".github/workflows/release-pipeline.yml").read_text()
        script = textwrap.dedent(text.split("  check-health:", 1)[1].split("        run: |\n", 1)[1])
        values = {
            "CHECK_RESULT": "success", "PAGES_CHECK": "success", "PPA_CHECK": "success",
            "PPA_HEALTH": "true", "SECURITY_CHECK": "success",
            "BUILD_REQUIRED": "false", "PAGES_REQUIRED": "false", "PPA_REQUIRED": "false",
            "BUILD_RESULT": "skipped", "PAGES_RESULT": "skipped", "PPA_RESULT": "skipped",
            "PREPARE_RESULT": "skipped", "PREFLIGHT_RESULT": "skipped",
        }
        values.update(overrides)
        return subprocess.run(["bash", "-c", script], env={**os.environ, **values},
                              text=True, capture_output=True, check=False)

    def test_no_update_skips_all_publication_jobs_successfully(self):
        self.assertEqual(self.run_health().returncode, 0)

    def test_successful_pages_only_release(self):
        self.assertEqual(self.run_health(BUILD_REQUIRED="true", BUILD_RESULT="success", PREPARE_RESULT="success",
                         PAGES_REQUIRED="true", PAGES_RESULT="success").returncode, 0)

    def test_required_jobs_failed_cancelled_or_skipped(self):
        for result in ("failure", "cancelled", "skipped"):
            for name in ("BUILD", "PAGES", "PPA"):
                with self.subTest(result=result, name=name):
                    outcome = self.run_health(**{f"{name}_REQUIRED": "true",
                                                 f"{name}_RESULT": result})
                    self.assertEqual(outcome.returncode, 1)
                    self.assertIn("Required ", outcome.stdout)

    def test_failed_ppa_preflight_is_reported_without_marking_pages_failed(self):
        result = self.run_health(BUILD_REQUIRED="true", PREPARE_RESULT="success",
                                 BUILD_RESULT="success", PAGES_REQUIRED="true",
                                 PAGES_RESULT="success", PPA_REQUIRED="true",
                                 PREFLIGHT_RESULT="failure", PPA_RESULT="skipped")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Required Launchpad architecture checks", result.stdout)
        self.assertNotIn("Required GitHub Pages", result.stdout)

    def test_invalid_decision_and_unexpected_publication(self):
        self.assertEqual(self.run_health(PAGES_REQUIRED="").returncode, 1)
        self.assertEqual(self.run_health(PAGES_RESULT="success").returncode, 1)

    def test_failed_checks_are_not_hidden_by_successful_other_channel(self):
        result = self.run_health(PPA_CHECK="failure", BUILD_REQUIRED="true",
                                 BUILD_RESULT="success", PAGES_REQUIRED="true",
                                 PAGES_RESULT="success")
        self.assertEqual(result.returncode, 1)
        self.assertIn("Launchpad PPA version check failed", result.stdout)


if __name__ == "__main__":
    unittest.main()

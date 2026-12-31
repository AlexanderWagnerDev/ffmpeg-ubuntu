# FFmpeg for Ubuntu

[![CI](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/ci.yml/badge.svg)](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/ci.yml)
[![Binary builds](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/binary-ci.yml/badge.svg)](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/binary-ci.yml)
[![Release pipeline](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/release-pipeline.yml/badge.svg)](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/release-pipeline.yml)

**Automatically updated community-maintained FFmpeg packages for Ubuntu.**

FFmpeg for Ubuntu builds the latest stable releases from officially signed FFmpeg source tarballs,
using Debian's FFmpeg packaging as an Ubuntu starting point. New stable releases, including future
major versions, are discovered automatically. Packages are distributed independently through a
[Launchpad PPA](https://launchpad.net/~alexanderwagnerdev/+archive/ubuntu/ffmpeg) and a
[signed GitHub Pages APT repository](https://alexanderwagnerdev.github.io/ffmpeg-ubuntu/).

This is an independent project, not an official FFmpeg or Ubuntu distribution.

## Installation

Before installing, confirm that binaries have been **successfully published** for your Ubuntu
release and architecture. Source builds alone do not prove package availability.

### Launchpad PPA

Once packages are available for your Ubuntu release:

```bash
sudo add-apt-repository ppa:alexanderwagnerdev/ffmpeg
sudo apt update
apt-cache policy ffmpeg
sudo apt install ffmpeg
ffmpeg -version
```

### GitHub Pages APT

A standalone signed APT repository that does not depend on Launchpad:

**<https://alexanderwagnerdev.github.io/ffmpeg-ubuntu/>**

See the [installation guide](docs/INSTALLATION.md) for the public keyring, APT source file,
verification, and removal instructions. Use the Pages repository **only after a successful
deployment**.

## Supported platforms

| Ubuntu                   | AMD64        | ARM64        |
| ------------------------ | ------------ | ------------ |
| **24.04 LTS (Noble)**    | Build target | Build target |
| **26.04 LTS (Resolute)** | Build target | Build target |
| **26.10 (Stonking)**     | Build target | Build target |

### Launchpad PPA architecture coverage

The **Launchpad PPA** builds binary packages from one signed source upload per Ubuntu release, using
the processor architectures enabled in the PPA's Launchpad settings. The intended PPA architecture
set is:

| Architecture | Ubuntu 24.04  | Ubuntu 26.04 | Ubuntu 26.10 |
| ------------ | ------------- | ------------ | ------------ |
| `amd64`      | Eligible      | Eligible     | Eligible     |
| `amd64v3`    | Not supported | Eligible     | Eligible     |
| `arm64`      | Eligible      | Eligible     | Eligible     |
| `armhf`      | Eligible      | Eligible     | Eligible     |
| `ppc64el`    | Eligible      | Eligible     | Eligible     |
| `riscv64`    | Eligible      | Eligible     | Eligible     |
| `s390x`      | Eligible      | Eligible     | Eligible     |

**Eligible does not mean enabled, built, or published.** Visit the
[FFmpeg PPA](https://launchpad.net/~alexanderwagnerdev/+archive/ubuntu/ffmpeg), select **Change
details → Processors**, and enable each available architecture. Some architectures or variants may
require Launchpad permission. Verify the resulting package build status separately for each Ubuntu
release and architecture; the automated source upload does not wait for Launchpad builds to finish.
Already uploaded source package versions may require a new upload with a higher package revision (or
an appropriate Launchpad rebuild mechanism) to trigger newly enabled architectures.

The **GitHub Pages APT repository** remains independently built and smoke-tested for only `amd64`
and `arm64` on all three Ubuntu releases. Unlike Launchpad, GitHub-hosted Linux runners do not
provide native builders for all of the other targets, so additional architecture builds require
separate build infrastructure and tests. Do not advertise additional architectures as available on
GitHub Pages until they have actually been published.

For PPA-targeted suites, native amd64/arm64 builds check dependencies; separate container jobs
resolve dependencies against the actual Ubuntu archive for amd64v3 (26.04+), armhf, ppc64el, riscv64
and s390x. QEMU is used for foreign CPU architectures. For amd64v3 the amd64 ABI is preserved and
the Ubuntu APT architecture variant is enabled and checked. Disabled intended processors are tested
and reported but do not block PPA uploads; enabled processors are required to pass. i386 is
intentionally unsupported because Ubuntu's partial port lacks necessary build dependencies. These
checks use the Ubuntu public archive, not Launchpad's private build chroot; package availability or
emulator differences can still cause later failures.

The
[full extra architecture validation workflow](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/emulated-build.yml)
can be started manually for a selected suite and architecture. It compiles the full FFmpeg package
and performs clean-container smoke tests. For amd64v3 it enables the archive variant and requests
x86-64-v3 C/C++ compiler flags; the result is a validation build, not a byte-identical Launchpad
variant build. Artifacts from this workflow are never published to either APT channel. A manual
release run can also enable `full_architecture_builds` to compile and smoke-test the selected
additional PPA architectures before uploading; normal automatic releases perform dependency checks
on those architectures to avoid hours of emulation for every update.

A **build target is not a guarantee that installable packages have been published**. Check the
[workflow results](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions) and
[PPA package status](https://launchpad.net/~alexanderwagnerdev/+archive/ubuntu/ffmpeg).

## Packages and features

The Debian FFmpeg source package produces the `ffmpeg` and `ffplay` tools, `ffprobe`, FFmpeg shared
libraries, and development packages, subject to successful native builds and packaging options.

- Current stable FFmpeg audio/video encoding, decoding, transcoding and streaming.
- APT-native dependency management and cryptographically signed repository metadata.
- AMD64 and ARM64 binary builds and installation tests for Ubuntu 24.04, 26.04 and 26.10.
- Public source packaging automation and transparent build results.

## Automated release pipeline

The
[FFmpeg release pipeline](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions/workflows/release-pipeline.yml)
is the **only scheduled publishing entry point**. It checks for updates every six hours at minute 17
(UTC; GitHub Actions may delay the actual start), and on pushes to `main` that change release
automation or scripts. It is also available through **Actions → FFmpeg release pipeline → Run
workflow** on the `main` branch.

1. **Check:** Resolve the latest official stable FFmpeg release and the exact Debian testing source
   version from a signed index. Read Ubuntu archive input versions for each supported release,
   compare the complete candidate Debian package version against all supported Pages architectures
   and active PPA sources, and check the PPA's enabled binary architectures and build states. Report
   recent Ubuntu FFmpeg security advisories.
2. **Build and test:** If Pages needs an update, prepare all three suites and build/test all six
   native targets to preserve the complete APT repository. For PPA-only updates, prepare and
   build/test just the affected suites. Source packages are built once and shared between native
   builds and the PPA dependency checks.
3. **Publish:** Only after the relevant tests pass, sign and deploy the GitHub Pages APT repository
   and/or sign and upload sources to Launchpad. PPA architecture checks run in parallel with native
   builds and block PPA publication when an enabled architecture fails; Pages does not depend on
   these extra checks.

The stages use
[reusable GitHub Actions workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows).
Source and binary artifacts stay in the **same pipeline run**, rather than rebuilding separately for
each publication channel. If neither channel needs updating, the pipeline exits without building.

Manual runs accept an optional positive `revision` (minimum package revision; empty selects the
automatic revision) and a `force` toggle (default `false`). The automatic revision starts at twice
the first-parent commit count affecting packaging scripts or the release build workflow. The Ubuntu
input fingerprint is recorded in source and binary package metadata; when a relevant Ubuntu or
packaging input changes, the pipeline allocates a higher even revision above historical versions for
the same Debian base. An unchanged fingerprint reuses the known generation rather than rebuilding at
every check. Odd manual revision minima round up to an even generation for PPA uploads. The next odd
revision is reserved for one automatic PPA recovery upload after failed or missing binary builds. A
still-failing recovery reports an error instead of endlessly uploading new sources. Set a higher
manual revision or retry the failed build in Launchpad after resolving the cause. `force=true`
rebuilds even when versions are unchanged; duplicate or older source uploads remain blocked. An
explicit revision is a minimum for that run; the current publication history may require a higher
revision.

The source-package workflow is manual-only; the binary validation workflow tests Noble and Stonking
on pull requests and all six native targets on manual runs. Production pushes use the release
pipeline instead of running duplicate native builds. Neither validation workflow has an independent
release schedule. The signing secrets must be configured before publishing; Launchpad's subsequent
builds are asynchronous and may still fail or require time to become available; the next scheduled
check examines their state.

### Package version format

The Ubuntu rebuilds use short, codename-tagged Debian versions without the old `+ubuntuXX.XX~ppaN`
suffix. For example, FFmpeg `7:9.0.2-6` with package revision `1` becomes:

| Ubuntu release | Package version         |
| -------------- | ----------------------- |
| 24.04 Noble    | `7:9.0.2-6+r1~noble`    |
| 26.04 Resolute | `7:9.0.2-6+r1~resolute` |
| 26.10 Stonking | `7:9.0.2-6+r1~stonking` |

Revision `2` gives `-6+r2~resolute`, and so on. Scheduled builds use automatic revisions, for
example `7:9.1-3+r110~noble`. The Debian epoch stays unchanged. During the intentional migration
from legacy package names to `+r`, remove active legacy sources from Launchpad first. APT sorts the
old `+zppa` suffix above `+r` at the same source base: existing installations may need a one-time
explicit downgrade to the new version, while fresh installations use the new published packages. The
release guard permits this naming migration only at the same or a newer Debian source base; modern
versions remain protected against downgrades. The input fingerprint is recorded in the source .dsc,
the ffmpeg binary control metadata, and the changelog, not the package version. The release checker
compares the metadata and allocates a higher even generation on changes, reserving the next odd
revision for one PPA recovery. When upstream is ahead of Debian, the fallback base records the donor
version (e.g. `7:9.1-0.9.0.2+6+r110~noble`) and sorts below the subsequent official Debian-based
rebuild. The release check compares full Debian versions with dpkg; already-current targets do not
trigger another build.

### Ubuntu archive and security watch

Every scheduled release check queries the official Ubuntu primary archive via Launchpad for the
newest published source versions in `Release`, `Updates` and `Security` for Noble, Resolute and
Stonking. Proposed, backports and obsolete sources are excluded. The summary records complete source
versions and pockets, including changes that do not require a rebuild.

- **Full source revision:** Ubuntu's FFmpeg source, debhelper, dpkg, default compiler toolchains and
  selected header-only packages. Ubuntu FFmpeg source changes trigger a new packaging generation and
  a review warning; the original Ubuntu source revision is recorded in the rebuilt changelog.
- **Upstream source version:** curated multimedia libraries, crypto, hardware acceleration and build
  tools (see `scripts/ubuntu_watch.py`). Distribution-only revisions of dynamically linked libraries
  are reported, not automatically treated as rebuild requirements; regular Ubuntu APT security
  updates deliver those fixes.
- **Security advisories:** Canonical's Ubuntu data in the central OSV database is queried by FFmpeg
  source package and supported Ubuntu release. CVEs and USNs modified in the last 30 days are linked
  as review leads. These records concern Ubuntu's stock package and do not establish whether the
  custom latest-stable build is vulnerable or fixed. Feed errors are surfaced in the final pipeline
  health check without blocking an otherwise validated publication.

If the Launchpad primary archive API is unavailable, the watcher falls back to fresh, signed Ubuntu
APT source indexes (Release, Updates and Security, all four components) in an isolated temporary
directory. If neither source can be verified, release planning stops rather than inventing a
fingerprint. The input token in the package version makes change detection durable across runs and
independent of expiring CI artifacts. A changed token is allocated a numerically higher revision;
unchanged tokens do not cause repeated scheduled builds. All builds still use signed Ubuntu APT
repositories and the same pinned upstream/Debian source. Ubuntu-only patches are **not automatically
imported**: particularly on older Ubuntu FFmpeg branches, review the patch and verify upstream
applicability before porting it. Relevant changes run the selected native targets and PPA dependency
checks; unrelated system updates do not trigger it. This is a source-package watch, not a complete
per-architecture dependency SBOM or a substitute for vulnerability assessment.

### Publication safeguards

The GitHub Pages and Launchpad version checks run **independently**. If either service is
unreachable, its own publishing channel is blocked while the other can still build and publish. The
overall pipeline reports the failed check as an error instead of silently reporting success.

Before deployment, the Pages publisher compares the candidate `ffmpeg` Debian package version
against the **live APT index** for all six supported Ubuntu/architecture targets using
`dpkg --compare-versions`. If even one candidate is older than the public version, the complete
Pages deployment is blocked and fails the Pages job; the Launchpad PPA upload can proceed
independently. The final health check also reports any required build or publication job that
failed, was cancelled, or was unexpectedly skipped. No-update runs remain successful.

For Launchpad, only `Published` and `Pending` source records count as active; `Superseded`,
`Deleted` and `Obsolete` records do not. The duplicate-upload guard still accounts for historical
uploaded versions, including `Superseded`, because Launchpad may reject a reused version number. If
a previously uploaded package was removed, the pipeline may use its reserved recovery revision;
otherwise explicitly increase the revision. The check inspects the currently enabled PPA processors
(excluding Noble's unsupported amd64v3), build states and actual publication of ffmpeg, ffplay and
the seven core FFmpeg shared-library packages, separately for every enabled architecture. Only
affected suites are selected for PPA uploads, with independent generation/recovery revisions; forced
publications still use the duplicate guard. Pending work is reported without duplicate uploads;
mixed failures and in-progress builds are reported, but recovery waits for all outstanding
builds/publications to settle. Newly missing binaries receive a 24-hour publication grace period.
Launchpad builds remain asynchronous and are checked again on the next scheduled run.

### Release changelog

Every Ubuntu source package now includes the **official FFmpeg release notes** for its exact
upstream version in `debian/changelog`, in addition to the Ubuntu packaging/rebuild entry. The notes
are read directly from the source tree's upstream `Changelog` (the official signed FFmpeg tarball
when updated, or the signed Debian source when already current), not a separately scraped web
summary. The PPA package's **Changelog** shows the release-specific features and fixes for each
Ubuntu version, rather than just a generic rebuild line. If the exact release section cannot be
found, the build fails rather than publishing misleading notes.

### Debhelper compatibility

The source packaging selects the compatibility level from the **target Ubuntu release**, rather than
the CI runner:

| Ubuntu release | Debhelper compatibility |
| -------------- | ----------------------- |
| 24.04 Noble    | 13                      |
| 26.04 Resolute | 13                      |
| 26.10 Stonking | 14                      |

The Stonking source-only package creation skips pre-clean on the Ubuntu 26.04 CI runner, where
debhelper 14 is unavailable. Native Stonking binary builds run the packaging rules in an Ubuntu
26.10 container with debhelper 14. Unexpected changes in Debian's upstream compatibility requirement
fail packaging for review.

## Build provenance

Debian packaging comes from the **signed Debian testing source index**. When the official FFmpeg
stable release is newer, its upstream-signed source tarball replaces Debian's older upstream source.
Ubuntu-specific packaging and library ABI adjustments are applied during source preparation. A
single six-hourly GitHub Actions cron checks both publication channels for new stable versions.
Native binary builds, dependency checks, and clean-container installation tests must pass before the
GitHub Pages channel can publish.

Launchpad runs a separate binary build after accepting a signed source upload. Availability and
results may differ across distribution channels.

Major FFmpeg upgrades can require packaging changes; failed builds block publication rather than
falling back to an older version.

**Upstream:** [FFmpeg](https://ffmpeg.org/) · **Debian source:**
[Debian FFmpeg](https://tracker.debian.org/pkg/ffmpeg) · **Automation:**
[GitHub Actions](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/actions)

## Contributions and support

For a package installation or compatibility issue,
[open an issue](https://github.com/AlexanderWagnerDev/ffmpeg-ubuntu/issues) and include the Ubuntu
version, architecture, package version, and full error message. See
[CONTRIBUTING.md](CONTRIBUTING.md) for development contributions and [SECURITY.md](SECURITY.md) for
private security reporting.

## License and attribution

The automation in this repository uses the [MIT License](LICENSE). FFmpeg, its included components,
and Debian packaging retain their own licenses and copyright notices; availability and permitted
redistribution of some codecs may vary by configuration and jurisdiction.

**This community-maintained package repository is not affiliated with or endorsed by FFmpeg, Debian,
Canonical, or Ubuntu.**

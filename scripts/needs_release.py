#!/usr/bin/env python3
"""Check whether official upstream stable FFmpeg is newer than a public channel."""

import argparse
import gzip
import json
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from check_launchpad import fetch_sources
from architectures import SERIES, eligible_arches
from package_version import SOURCE_VERSION_RE, ubuntu_version
from ppa_health import active_source, binary_health, enabled_arches, OWNER, ARCHIVE
from release_plan import compare_versions, newest
from latest_release import version_tuple


def upstream_from_debian_version(value: str) -> str | None:
    match = re.match(r"^(?:[0-9]+:)?([0-9]+(?:\.[0-9]+)+)-", value)
    return match.group(1) if match else None


def publication_needs_update(
    latest: str, published_versions: list[str], series: str | None = None
) -> bool:
    versions = [(v, upstream_from_debian_version(v)) for v in published_versions]
    known = [(v, upstream) for v, upstream in versions if upstream]
    if not known:
        return True
    newest_upstream = max(version_tuple(upstream) for _, upstream in known)
    if newest_upstream < version_tuple(latest):
        return True
    if newest_upstream > version_tuple(latest) or series is None:
        return False

    # Migrate already-published releases from +ubuntuXX.XX~ppaN to
    # +zppaN~codename automatically, even if the upstream FFmpeg version is unchanged.
    if series not in SERIES:
        raise ValueError(f"Unsupported Ubuntu release: {series}")
    suffix = re.compile(rf"\+zppa[1-9][0-9]*(?:\+u[a-f0-9]{{12}})?~{re.escape(series)}$")
    return not any(
        upstream == latest and suffix.search(version)
        for version, upstream in known
    )




def get_pages_versions(series: str, arch: str = "amd64") -> list[str]:
    if series not in SERIES:
        raise ValueError(f"Unsupported Ubuntu release: {series}")
    if arch not in ("amd64", "arm64"):
        raise ValueError(f"Unsupported APT architecture: {arch}")
    url = (
        "https://alexanderwagnerdev.github.io/ffmpeg-ubuntu/"
        f"dists/{series}/main/binary-{arch}/Packages.gz"
    )
    request = Request(url, headers={"User-Agent": "ffmpeg-ubuntu-updates/1.0"})
    try:
        with urlopen(request, timeout=30) as response:
            data = response.read(5_000_000)
    except HTTPError as exc:
        if exc.code == 404:
            return []  # First Pages deployment has not occurred yet.
        raise
    text = gzip.decompress(data).decode("utf-8")
    result = []
    for section in text.split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in section.splitlines()
            if ": " in line and not line[0].isspace()
        )
        if fields.get("Package") == "ffmpeg" and "Version" in fields:
            result.append(fields["Version"])
    return result


def ordering_base(base: str, versions: dict) -> str:
    """Retain a legacy ordering anchor only while Debian has not overtaken it.

    Legacy dot generations can sort above later Debian point revisions.
    Strip the suite from those versions to create a one-time migration anchor.
    Subsequent +zppa generations retain that anchor until Debian moves past it.
    """
    parsed = SOURCE_VERSION_RE.fullmatch(base)
    if not parsed:
        raise ValueError(f"Invalid source base: {base}")
    anchors = [base]
    for series, values in versions.items():
        for version in values:
            current = re.fullmatch(
                rf"(.+)\+zppa[1-9][0-9]*(?:\+u[a-f0-9]{{12}})?~{re.escape(series)}", version)
            legacy = re.fullmatch(
                rf"(.+\.[1-9][0-9]*(?:\+u[a-f0-9]{{12}})?)~{re.escape(series)}", version)
            match = current or legacy
            if not match:
                continue
            anchor = match.group(1)
            parts = SOURCE_VERSION_RE.fullmatch(anchor)
            if parts and all(parts.group(key) == parsed.group(key)
                             for key in ("epoch", "upstream")):
                anchors.append(anchor)
    return newest(anchors)


def select_channel_revision(base: str, requested: int, fingerprint: str,
                            versions: dict, *, recovery: bool = False) -> tuple[int, int]:
    """Reuse a fingerprint's generation; allocate a higher one only on a change.

    A digest identifies inputs, not version ordering. Numeric revisions preserve
    monotonic upgrades even when the new digest sorts below the previous digest.
    Historical PPA versions participate so failed or removed uploads are not reused.
    """
    seen = []
    for series, values in versions.items():
        pattern = re.compile(rf"^{re.escape(base)}\+zppa([1-9][0-9]*)(?:\+u([a-f0-9]{{12}}))?~{re.escape(series)}$")
        for version in values:
            match = pattern.fullmatch(version)
            if match:
                seen.append((int(match.group(1)), match.group(2) or ""))
    highest = max((rev for rev, _ in seen), default=0)
    if highest and any(rev == highest and digest != fingerprint for rev, digest in seen):
        # Allocate the next even revision, reserving its successor for recovery.
        revision = max(requested, (highest // 2 + 1) * 2)
        print("::warning::Ubuntu/packaging inputs changed; review Ubuntu FFmpeg source deltas in the archive watch")
    else:
        # Pages repairs must never downgrade an odd recovery version. PPA uses
        # the even generation and its reserved odd recovery only once.
        existing = highest - highest % 2 if recovery else highest
        revision = max(requested, existing)
    if recovery and revision % 2:
        revision += 1  # Round odd manual minima up to reserve a distinct recovery.
    return revision, revision + 1 if revision % 2 == 0 else revision


def pages_decision(base: str, revision: int | dict, fingerprint: str = "", indexes=None) -> bool:
    needed = False
    ahead = []
    for series in SERIES:
        candidate = ubuntu_version(base, series, revision[series] if isinstance(revision, dict) else revision, fingerprint)
        for arch in ("amd64", "arm64"):
            versions = indexes[series, arch] if indexes is not None else get_pages_versions(series, arch)
            current = newest(versions)
            changed = current is None or compare_versions(current, candidate) < 0
            print(f"pages/{series}/{arch}: {current or 'none'}; candidate {candidate}: {changed}")
            needed |= changed
            if current is not None and compare_versions(current, candidate) > 0:
                ahead.append(f"{series}/{arch}: {current} > {candidate}")
    if needed and ahead:
        raise RuntimeError("Pages repair would downgrade existing targets; increase revision: " + "; ".join(ahead))
    return needed


def ppa_suite_decision(candidate: str, repair: str, sources: list[dict], arches: set[str]):
    """Return (update, repair_required, healthy), avoiding reused source versions."""
    active = active_source(sources)
    history = newest([s["source_package_version"] for s in sources])
    if active is None or compare_versions(active["source_package_version"], candidate) < 0:
        if history is None or compare_versions(candidate, history) > 0:
            return True, False, True
        if compare_versions(repair, history) > 0:
            if active is not None:
                status, messages = binary_health(active, arches)
                if status in {"pending", "pending_failed"}:
                    print(f"::warning::Recovery deferred: {'; '.join(messages)}")
                    return False, False, status == "pending"
            return True, True, True
        print("::error::Candidate version already used; explicitly increase revision")
        return False, False, False

    current = active["source_package_version"]
    status, messages = binary_health(active, arches)
    print(f"PPA {current}: {status}; {'; '.join(messages)}")
    if status == "pending_failed":
        print("::warning::Recovery deferred until outstanding builds/publications settle")
        return False, False, False
    if status != "failed":
        return False, False, True
    if history is not None and compare_versions(repair, history) > 0:
        print("::warning::One automatic recovery upload will be attempted")
        return True, True, True
    print("::error::PPA builds or publications failed; inspect Launchpad and retry or increase revision")
    return False, False, False


def ppa_decision(base: str, generations: dict, fingerprint: str = "", records=None, enabled=None):
    """Return upload targets, recovery targets, and per-suite build revisions."""
    enabled = enabled_arches() if enabled is None else enabled
    targets, recoveries, revisions, healthy = [], [], {}, True
    for series in SERIES:
        eligible = eligible_arches(series)
        arches = enabled & eligible
        if eligible - enabled:
            print(f"::warning::PPA {series}: intended but not enabled: {sorted(eligible - enabled)}")
        if not arches:
            raise ValueError(f"No eligible enabled PPA processors for {series}")
        sources = records[series] if records is not None else fetch_sources(OWNER, ARCHIVE, series)
        revision, repair_revision = generations[series]
        candidate = ubuntu_version(base, series, revision, fingerprint)
        repair = ubuntu_version(base, series, repair_revision, fingerprint)
        print(f"ppa/{series}: candidate {candidate}; enabled: {sorted(arches)}")
        update, retry, ok = ppa_suite_decision(candidate, repair, sources, arches)
        if update:
            targets.append(series)
        if retry:
            recoveries.append(series)
        # Keep an already-used recovery revision as a build floor, even if
        # only Pages currently needs publication.
        history = newest([s["source_package_version"] for s in sources])
        revisions[series] = repair_revision if retry or (
            history and compare_versions(history, repair) == 0
        ) else revision
        healthy &= ok
    return targets, recoveries, revisions, healthy


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=["ppa", "pages"], required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--revision", type=int, required=True)
    parser.add_argument("--fingerprint", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{12}", args.fingerprint):
        raise ValueError("Invalid Ubuntu build-input fingerprint")
    targets, recoveries, healthy = [], [], True
    enabled = set()
    if args.channel == "pages":
        indexes = {(series, arch): get_pages_versions(series, arch)
                   for series in SERIES for arch in ("amd64", "arm64")}
        versions = {series: [v for arch in ("amd64", "arm64") for v in indexes[series, arch]]
                    for series in SERIES}
        base = ordering_base(args.base, versions)
        revisions = {series: select_channel_revision(base, args.revision, args.fingerprint,
                     {series: values})[0] for series, values in versions.items()}
        needed = pages_decision(base, revisions, args.fingerprint, indexes)
    else:
        records = {series: fetch_sources(OWNER, ARCHIVE, series) for series in SERIES}
        versions = {series: [s["source_package_version"] for s in entries]
                    for series, entries in records.items()}
        base = ordering_base(args.base, versions)
        generations = {series: select_channel_revision(base, args.revision, args.fingerprint,
                       {series: values}, recovery=True) for series, values in versions.items()}
        enabled = enabled_arches()
        targets, recoveries, revisions, healthy = ppa_decision(base, generations, args.fingerprint, records, enabled)
        needed = bool(targets)
    recovery = bool(recoveries)
    print(f"Update needed: {needed}; PPA targets: {targets}; recovery: {recoveries}; healthy: {healthy}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            for name, value in (("update", needed), ("recovery", recovery), ("healthy", healthy)):
                handle.write(f"{name}={str(value).lower()}\n")
            handle.write(f"base={base}\n")
            for name, value in (("revisions", revisions), ("targets", targets), ("recoveries", recoveries), ("enabled_arches", sorted(enabled))):
                handle.write(f"{name}={json.dumps(value, separators=(',', ':'))}\n")


if __name__ == "__main__":
    main()

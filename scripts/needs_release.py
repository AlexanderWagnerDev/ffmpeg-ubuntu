#!/usr/bin/env python3
"""Check whether official upstream stable FFmpeg is newer than a public channel."""

import argparse
import gzip
import json
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlparse

from check_launchpad import fetch_sources, relevant_source_history
from architectures import SERIES, eligible_arches
from package_version import ubuntu_version, legacy_migration_allowed
from release_metadata import FIELD, fingerprint as validate_fingerprint, source_metadata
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

    # Migrate legacy package names even if FFmpeg itself is unchanged.
    if series not in SERIES:
        raise ValueError(f"Unsupported Ubuntu release: {series}")
    suffix = re.compile(rf"\+r[1-9][0-9]*~{re.escape(series)}$")
    return not any(
        upstream == latest and suffix.search(version)
        for version, upstream in known
    )




def get_pages_records(series: str, arch: str = "amd64") -> list[dict]:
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
            result.append(fields)
    return result


def get_pages_versions(series: str, arch: str = "amd64") -> list[str]:
    return [record["Version"] for record in get_pages_records(series, arch)]


def revision_pattern(base, series):
    return re.compile(rf"^{re.escape(base)}\+r([1-9][0-9]*)~{re.escape(series)}$")


def source_fingerprint(record):
    """Read the exact uploaded .dsc, not the current archive's Sources index."""
    link = record["self_link"]
    parsed = urlparse(link)
    if parsed.scheme != "https" or parsed.netloc != "api.launchpad.net" or parsed.query:
        raise ValueError("Unexpected Launchpad source API link")
    headers = {"User-Agent": "ffmpeg-ubuntu-updates/1.0"}
    with urlopen(Request(link + "?ws.op=sourceFileUrls", headers=headers), timeout=30) as response:
        urls = json.load(response)
    if not isinstance(urls, list):
        raise ValueError("Unexpected sourceFileUrls response")
    dscs = [url for url in urls if isinstance(url, str) and urlparse(url).path.endswith(".dsc")]
    if len(dscs) != 1:
        raise ValueError("Expected exactly one Launchpad source .dsc")
    url = dscs[0]
    allowed = {"launchpad.net", "launchpadlibrarian.net", "ppa.launchpadcontent.net"}
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc not in allowed:
        raise ValueError("Unexpected Launchpad .dsc URL")
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        final = urlparse(response.geturl())
        if final.scheme != "https" or final.netloc not in allowed:
            raise ValueError("Unexpected Launchpad .dsc redirect")
        data = response.read(524289)
    if len(data) > 524288:
        raise ValueError("Launchpad .dsc exceeds size limit")
    return source_metadata(data.decode("utf-8"), record["source_package_version"])


def latest_source_fingerprints(base, series, records):
    pattern = revision_pattern(base, series)
    candidates = [s for s in records if pattern.fullmatch(s["source_package_version"])]
    if not candidates:
        return {}
    version = newest([s["source_package_version"] for s in candidates])
    same = [s for s in candidates if s["source_package_version"] == version]
    # Prefer the live record over removed copies of the same version.
    record = next((s for s in same if s.get("status") in {"Published", "Pending"}), None)
    if record is None:
        # Removed sources may no longer have downloadable .dsc files.
        # Keep their revision reserved, but allocate a fresh generation.
        return {}
    return {version: source_fingerprint(record)}


def select_channel_revision(base: str, requested: int, fingerprint: str,
                            versions: dict, *, recovery: bool = False,
                            fingerprints=None) -> tuple[int, int]:
    """Reuse the highest generation only when its package metadata agrees."""
    seen = []
    fingerprints = fingerprints or {}
    for series, values in versions.items():
        pattern = revision_pattern(base, series)
        for version in values:
            match = pattern.fullmatch(version)
            if match:
                seen.append((int(match.group(1)), fingerprints.get(version, "")))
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
            legacy = [v for v in versions if legacy_migration_allowed(candidate, v)]
            if legacy:
                print(f"::warning::Pages {series}/{arch}: replacing legacy package name; installed clients may need an explicit downgrade")
            current = newest([v for v in versions if v not in legacy])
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
    history = newest([s["source_package_version"] for s in relevant_source_history(candidate, sources)])
    if active and legacy_migration_allowed(candidate, active["source_package_version"]) and compare_versions(active["source_package_version"], candidate) > 0:
        print("::error::Delete the active legacy source in Launchpad before publishing +r")
        return False, False, False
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
        records = {(series, arch): get_pages_records(series, arch)
                   for series in SERIES for arch in ("amd64", "arm64")}
        indexes = {key: [record["Version"] for record in entries]
                   for key, entries in records.items()}
        fingerprints = {}
        for (series, _), entries in records.items():
            for record in entries:
                version = record["Version"]
                if not revision_pattern(args.base, series).fullmatch(version):
                    continue
                token = validate_fingerprint(record.get(FIELD, ""))
                if version in fingerprints and fingerprints[version] != token:
                    raise ValueError("Pages architectures disagree on package fingerprint")
                fingerprints[version] = token
        versions = {series: [v for arch in ("amd64", "arm64") for v in indexes[series, arch]]
                    for series in SERIES}
        base = args.base
        revisions = {series: select_channel_revision(base, args.revision, args.fingerprint,
                     {series: values}, fingerprints=fingerprints)[0] for series, values in versions.items()}
        needed = pages_decision(base, revisions, args.fingerprint, indexes)
    else:
        records = {series: fetch_sources(OWNER, ARCHIVE, series) for series in SERIES}
        versions = {series: [s["source_package_version"] for s in entries]
                    for series, entries in records.items()}
        base = args.base
        generations = {series: select_channel_revision(base, args.revision, args.fingerprint,
                       {series: values}, recovery=True,
                       fingerprints=latest_source_fingerprints(base, series, records[series])) for series, values in versions.items()}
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

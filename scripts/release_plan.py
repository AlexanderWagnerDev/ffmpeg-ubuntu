#!/usr/bin/env python3
"""Resolve one stable FFmpeg and signed Debian source version for the entire run."""
import os
import json
import re
import subprocess
from functools import cmp_to_key

from latest_release import latest_release
from package_version import SOURCE_VERSION_RE

APT_OPTIONS = [
    "-o", "Dir::Etc::sourcelist=/etc/apt/sources.list.d/ffmpeg-debian-source.sources",
    "-o", "Dir::Etc::sourceparts=-",
]


def compare_versions(left: str, right: str) -> int:
    for op, value in (("lt", -1), ("gt", 1)):
        result = subprocess.run(["dpkg", "--compare-versions", left, op, right], check=False)
        if result.returncode == 0:
            return value
        if result.returncode != 1:
            raise RuntimeError(f"dpkg comparison failed: {left} {op} {right}")
    return 0


def newest(versions: list[str]) -> str | None:
    return max(versions, key=cmp_to_key(compare_versions), default=None)


def debian_source_version() -> str:
    output = subprocess.check_output(
        ["apt-cache", *APT_OPTIONS, "showsrc", "ffmpeg"], text=True
    )
    versions = []
    for section in output.split("\n\n"):
        if not re.search(r"(?m)^Package: ffmpeg$", section):
            continue
        version = re.search(r"(?m)^Version: (\S+)$", section)
        if version and SOURCE_VERSION_RE.fullmatch(version.group(1)):
            versions.append(version.group(1))
    result = newest(versions)
    if result is None:
        raise RuntimeError("No ffmpeg source version in signed Debian testing index")
    return result


def package_base(debian: str, upstream: str) -> str:
    match = SOURCE_VERSION_RE.fullmatch(debian)
    if not match or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", upstream):
        raise ValueError("Invalid source or upstream version")
    debian_upstream = match.group("upstream")
    order = compare_versions(debian_upstream, upstream)
    if order > 0:
        raise ValueError("Debian source is ahead of the latest official stable FFmpeg")
    if order == 0:
        return debian
    # Keep upstream-only releases below Debian's eventual -1 packaging, but
    # include the donor version so updated Debian packaging is not lost.
    epoch = f'{match.group("epoch")}:' if match.group("epoch") else ""
    return f'{epoch}{upstream}-0.{debian_upstream}+{match.group("revision")}'


def validate_ordering_base(canonical: str, selected: str) -> str:
    """An ordering anchor must keep the actual epoch/upstream and not downgrade."""
    actual, override = map(SOURCE_VERSION_RE.fullmatch, (canonical, selected))
    if (not actual or not override
            or any(actual.group(k) != override.group(k) for k in ("epoch", "upstream"))
            or compare_versions(selected, canonical) < 0):
        raise ValueError("Invalid package ordering base")
    return selected


def main():
    stable = latest_release()
    debian = debian_source_version()
    base = package_base(debian, stable)
    count = int(subprocess.check_output(
        ["git", "rev-list", "--count", "--first-parent", "HEAD", "--",
         "scripts", ".github/workflows/build-release.yml", ".github/workflows/prepare-release.yml"], text=True
    ))
    # Reserve the following odd revision for one bounded PPA recovery attempt.
    automatic = max(2, 2 * count)
    requested = os.environ.get("REQUESTED_REVISION", "") or str(automatic)
    if not re.fullmatch(r"[1-9][0-9]*", requested):
        raise ValueError("Revision must be a positive integer")
    revision = max(automatic, int(requested))
    # Lazy import avoids a module cycle: the watcher uses compare_versions.
    from ubuntu_watch import scan
    fingerprint, snapshot = scan(f"{count}:{stable}:{debian}")
    ubuntu_sources = json.dumps({series: sources['ffmpeg']['version']
                                 for series, sources in snapshot.items()}, separators=(',', ':'))
    print(f"Stable {stable}; Debian source {debian}; base {base}; revision {revision}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        for key, value in (("stable", stable), ("debian", debian), ("base", base),
                           ("revision", revision), ("fingerprint", fingerprint),
                           ("ubuntu_sources", ubuntu_sources)):
            handle.write(f"{key}={value}\n")


if __name__ == "__main__":
    main()

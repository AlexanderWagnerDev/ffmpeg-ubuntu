#!/usr/bin/env python3
"""Generate compact Ubuntu FFmpeg package versions."""

import argparse
import re
import subprocess

SERIES = {"noble": "24.04", "resolute": "26.04", "stonking": "26.10"}
SOURCE_VERSION_RE = re.compile(r"^(?:(?P<epoch>[0-9]+):)?(?P<upstream>[0-9][A-Za-z0-9.+:~]*)-(?P<revision>[A-Za-z0-9.+~]+)$")


def ubuntu_version(debian_version: str, series: str, revision: int, fingerprint: str = "") -> str:
    if series not in SERIES:
        raise ValueError(f"Unsupported Ubuntu series: {series}")
    if revision < 1:
        raise ValueError("PPA revision must be a positive integer")
    match = SOURCE_VERSION_RE.fullmatch(debian_version)
    if not match:
        raise ValueError(f"Invalid Debian source version: {debian_version}")
    upstream = match.group("upstream")
    if int(upstream.split(".", 1)[0]) < 9:
        raise ValueError(f"Unsupported FFmpeg release: {upstream}")
    # Keep the actual Debian epoch and packaging revision.
    if fingerprint and not re.fullmatch(r"[a-f0-9]{12}", fingerprint):
        raise ValueError("Invalid Ubuntu build-input fingerprint")
    return f"{debian_version}+r{revision}~{series}"


def legacy_migration_allowed(candidate: str, published: str) -> bool:
    """Permit replacing a legacy name only at the same or a newer source base."""
    target = re.fullmatch(r"(.+)\+r[1-9][0-9]*~(noble|resolute|stonking)", candidate)
    if not target:
        return False
    series = target.group(2)
    old = re.fullmatch(rf"(.+)\+zppa[1-9][0-9]*(?:\+u[a-f0-9]{{12}})?~({series})", published)
    if old is None:
        # Earlier package generations used .N~suite or +ubuntuXX.XX~ppaN.
        old = re.fullmatch(rf"(.+)\.[1-9][0-9]*(?:\+u[a-f0-9]{{12}})?~({series})", published)
    if old is None:
        old = re.fullmatch(rf"(.+)\+ubuntu{re.escape(SERIES[series])}~ppa[1-9][0-9]*", published)
    if not old:
        return False
    if not all(SOURCE_VERSION_RE.fullmatch(m.group(1)) for m in (target, old)):
        return False
    result = subprocess.run(
        ["dpkg", "--compare-versions", target.group(1), "ge", old.group(1)], check=False
    )
    if result.returncode not in (0, 1):
        raise RuntimeError("Unable to compare legacy package bases")
    return result.returncode == 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("debian_version")
    parser.add_argument("series", choices=sorted(SERIES))
    parser.add_argument("revision", type=int)
    parser.add_argument("--ubuntu-fingerprint", default="")
    args = parser.parse_args()
    try:
        print(ubuntu_version(args.debian_version, args.series, args.revision, args.ubuntu_fingerprint))
    except ValueError as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

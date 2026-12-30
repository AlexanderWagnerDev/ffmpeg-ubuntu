#!/usr/bin/env python3
"""Watch published Ubuntu source-package inputs without installing Ubuntu packages.

Use the official Ubuntu primary archive API; ignore proposed/backports and
historical sources. Actual package acquisition remains through signed APT.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode

from check_launchpad import BASE, collection
from release_plan import newest

SERIES = ("noble", "resolute", "stonking")
POCKETS = {"Release", "Updates", "Security"}
# Ubuntu FFmpeg packaging changes must be reviewed, never blindly transplanted
# from older Ubuntu upstream releases. Track the exact source revision.
EXACT = ("ffmpeg", "debhelper", "dpkg", "gcc-defaults", "llvm-defaults",
         "nv-codec-headers", "vulkan-headers")
# Dynamic libraries generally receive distro security revisions via normal APT.
# Watch upstream changes for rebuilds (and report EVERY source revision).
UPSTREAM = ("x264", "x265", "aom", "dav1d", "svt-av1", "srt", "librist",
            "openssl", "gnutls28", "libplacebo", "vulkan-loader", "libva",
            "libvdpau", "onevpl", "libvpl", "binutils", "nasm", "pkgconf")
ARCHIVE = f"{BASE}/ubuntu/+archive/primary"


def published_source(series: str, package: str) -> dict | None:
    query = urlencode({
        "ws.op": "getPublishedSources", "source_name": package,
        "exact_match": "true", "distro_series": f"{BASE}/ubuntu/{series}",
        "status": "Published", "ws.size": 100,
    })
    url = f"{ARCHIVE}?{query}"
    for attempt in range(3):
        try:
            entries = collection(url)
            break
        except (URLError, TimeoutError) as exc:
            if isinstance(exc, HTTPError) and exc.code != 429 and exc.code < 500:
                raise
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)
    current = [e for e in entries if e.get("status") == "Published"
               and e.get("pocket") in POCKETS]
    if any(not re.fullmatch(r"(?:[0-9]+:)?[0-9][A-Za-z0-9.+~:-]*", e.get("source_package_version", ""))
           for e in current):
        raise ValueError(f"Unexpected Ubuntu source version for {series}/{package}")
    version = newest([e["source_package_version"] for e in current])
    if version is None:
        if package == "ffmpeg":
            raise RuntimeError(f"No published Ubuntu ffmpeg source for {series}")
        return None  # optional library may not exist in this suite
    pockets = sorted({e["pocket"] for e in current if e["source_package_version"] == version})
    return {"version": version, "pockets": pockets}


def fingerprint(snapshot: dict, packaging_generation: str) -> str:
    """Only build-affecting inputs enter the version token."""
    selected = {}
    for series, sources in sorted(snapshot.items()):
        selected[series] = {}
        for package, record in sorted(sources.items()):
            if record is None:
                selected[series][package] = None
                continue
            version = record["version"]
            if package in UPSTREAM:
                # Ubuntu native packages have no Debian revision suffix.
                version = version.split(":", 1)[-1].rsplit("-", 1)[0]
            selected[series][package] = version
    payload = json.dumps({"schema": 1, "packaging": packaging_generation,
                          "inputs": selected}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:12]


def scan(packaging_generation: str) -> tuple[str, dict]:
    targets = [(series, package) for series in SERIES for package in (*EXACT, *UPSTREAM)]
    snapshot = {series: {} for series in SERIES}
    with ThreadPoolExecutor(max_workers=4) as executor:
        for (series, package), record in zip(targets, executor.map(
                lambda target: published_source(*target), targets)):
            snapshot[series][package] = record
    token = fingerprint(snapshot, packaging_generation)
    print(f"Ubuntu input fingerprint: {token}")
    rows = ["### Ubuntu archive watch", "",
            "| Suite | Source | Published version | Pocket(s) | Rebuild policy |",
            "| --- | --- | --- | --- | --- |"]
    for series, sources in snapshot.items():
        for package, record in sources.items():
            version = record["version"] if record else "not published"
            pockets = ", ".join(record["pockets"]) if record else "-"
            policy = "full revision / Ubuntu delta review" if package == "ffmpeg" else (
                "full revision" if package in EXACT else "upstream version")
            print(f"ubuntu/{series}/{package}: {version} ({pockets}); {policy}")
            rows.append(f"| {series} | {package} | {version} | {pockets} | {policy} |")
    rows += ["", "**Ubuntu FFmpeg source revisions are monitored for review.**",
             "Ubuntu-only patches, including security backports, are not automatically applied to the latest upstream source.",
             "Dynamic library distribution-only security revisions are reported; normal signed Ubuntu APT updates deliver those fixes."]
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write("\n".join(rows) + "\n")
    return token, snapshot

#!/usr/bin/env python3
"""Watch published Ubuntu source-package inputs without installing Ubuntu packages.

Use the official Ubuntu primary archive API, with signed Ubuntu APT source
indexes as an independent fallback. Ignore proposed/backports and history.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path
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
COMPONENTS = ("main", "restricted", "universe", "multiverse")
UBUNTU_KEYRING = Path("/usr/share/keyrings/ubuntu-archive-keyring.gpg")
VERSION_PATTERN = re.compile(r"(?:[0-9]+:)?[0-9][A-Za-z0-9.+~:-]*")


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
    if any(not VERSION_PATTERN.fullmatch(e.get("source_package_version", ""))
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


def launchpad_snapshot() -> dict:
    targets = [(series, package) for series in SERIES for package in (*EXACT, *UPSTREAM)]
    snapshot = {series: {} for series in SERIES}
    with ThreadPoolExecutor(max_workers=4) as executor:
        try:
            for (series, package), record in zip(targets, executor.map(
                    lambda target: published_source(*target), targets)):
                snapshot[series][package] = record
        except Exception:
            # Stop queued calls on an outage instead of retrying every source
            # package before switching to the independent archive.
            executor.shutdown(wait=True, cancel_futures=True)
            raise
    return snapshot


def source_records(lines):
    """Read only top-level Package/Version fields from a Debian Sources index."""
    package = version = None
    for line in lines:
        if line.startswith("Package: "):
            package = line.split(": ", 1)[1].strip()
        elif line.startswith("Version: "):
            version = line.split(": ", 1)[1].strip()
        elif not line.strip():
            if package in (*EXACT, *UPSTREAM):
                if not version or not VERSION_PATTERN.fullmatch(version):
                    raise ValueError(f"Invalid source index version for {package}")
                yield package, version
            package = version = None
    if package in (*EXACT, *UPSTREAM):
        if not version or not VERSION_PATTERN.fullmatch(version):
            raise ValueError(f"Invalid source index version for {package}")
        yield package, version


def apt_snapshot() -> dict:
    """Get the same inputs directly from authenticated Ubuntu source indexes.

    Use a fresh, isolated APT state: no installed package changes, no stale
    indexes, no third-party repositories, no unsigned releases.
    """
    if not UBUNTU_KEYRING.is_file():
        raise RuntimeError("Ubuntu archive keyring required for signed APT fallback")
    snapshot = {}
    packages = (*EXACT, *UPSTREAM)
    for series in SERIES:
        pockets = {series: "Release", f"{series}-updates": "Updates",
                   f"{series}-security": "Security"}
        with tempfile.TemporaryDirectory(prefix="ffmpeg-ubuntu-watch-") as directory:
            root = Path(directory)
            lists = root / "lists"
            lists.mkdir()
            (lists / "partial").mkdir()
            (root / "cache").mkdir()
            sources = root / "ubuntu.list"
            sources.write_text("".join(
                f"deb-src [signed-by={UBUNTU_KEYRING}] "
                f"https://{'security' if pocket == 'Security' else 'archive'}.ubuntu.com/ubuntu "
                f"{suite} {' '.join(COMPONENTS)}\n"
                for suite, pocket in pockets.items()), encoding="utf-8")
            options = [
                "-o", f"Dir::Etc::sourcelist={sources}",
                "-o", "Dir::Etc::sourceparts=-",
                "-o", f"Dir::State::lists={lists}",
                "-o", f"Dir::Cache={root / 'cache'}",
                "-o", "APT::Update::Error-Mode=any",
                "-o", "Acquire::Retries=2",
                "-o", "Acquire::https::Timeout=30",
                "-o", "Acquire::AllowInsecureRepositories=false",
                "-o", "APT::Get::AllowUnauthenticated=false",
            ]
            subprocess.run(["apt-get", *options, "update"], check=True, timeout=600)
            targets = subprocess.check_output(
                ["apt-get", *options, "indextargets", "--format",
                 "$(FILENAME)|$(RELEASE)|$(COMPONENT)", "Identifier: Sources"],
                text=True, timeout=60)
            expected = {(suite, component) for suite in pockets for component in COMPONENTS}
            records = {package: [] for package in packages}
            found = set()
            for line in targets.splitlines():
                filename, suite, component = line.split("|")
                target = (suite, component)
                path = Path(filename)
                if target not in expected or target in found or path.parent != lists or not path.is_file():
                    raise RuntimeError(f"Unexpected or missing Ubuntu source index: {line}")
                found.add(target)
                # APT chooses the local compression type; apt-helper handles it.
                data = subprocess.check_output(
                    ["/usr/lib/apt/apt-helper", "cat-file", filename], text=True, timeout=120)
                for package, version in source_records(data.splitlines()):
                    records[package].append((version, pockets[suite]))
            if found != expected:
                raise RuntimeError(f"Incomplete signed Ubuntu source indexes: {expected - found}")
            snapshot[series] = {}
            for package, entries in records.items():
                version = newest([value for value, _ in entries])
                if version is None and package == "ffmpeg":
                    raise RuntimeError(f"No Ubuntu ffmpeg source for {series}")
                snapshot[series][package] = (
                    {"version": version, "pockets": sorted({pocket for value, pocket in entries
                                                          if value == version})}
                    if version is not None else None)
    return snapshot


def scan(packaging_generation: str) -> tuple[str, dict]:
    try:
        snapshot = launchpad_snapshot()
    except (URLError, TimeoutError, OSError, ValueError, RuntimeError) as exc:
        print(f"::warning::Ubuntu Launchpad archive query failed ({exc}); using signed Ubuntu APT source indexes")
        snapshot = apt_snapshot()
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

"""Read Launchpad publication and build state without credentials or mutations."""
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from check_launchpad import archive_url, collection, fetch_json
from release_plan import newest
from architectures import SUPPORTED

OWNER = "alexanderwagnerdev"
ARCHIVE = "ffmpeg"

# Match SONAME package names without hardcoding the FFmpeg major version.
CORE = ("ffmpeg", "ffplay", "libavcodec", "libavdevice", "libavfilter",
        "libavformat", "libavutil", "libswresample", "libswscale")
PENDING = {"Needs building", "Currently building", "Uploading build",
           "Gathering build output", "Cancelling build"}


def enabled_arches() -> set[str]:
    archive = fetch_json(archive_url(OWNER, ARCHIVE))
    result = {entry["name"] for entry in collection(archive["processors_collection_link"])}
    if result - SUPPORTED:
        print(f"::warning::Enabled processors outside supported PPA targets (i386 is not supported): {sorted(result - SUPPORTED)}")
    supported = result & SUPPORTED
    if not supported:
        raise ValueError(f"No supported enabled PPA processors: {result}")
    return supported


def active_source(sources: list[dict]) -> dict | None:
    known_statuses = {"Published", "Pending", "Superseded", "Deleted", "Obsolete"}
    if any(s.get("status") not in known_statuses for s in sources):
        raise ValueError("Unrecognized Launchpad source status")
    active = [s for s in sources if s.get("status") in {"Published", "Pending"}]
    version = newest([s["source_package_version"] for s in active])
    return next((s for s in active if s["source_package_version"] == version), None)


def source_collection(source: dict, op: str) -> list[dict]:
    return collection(source["self_link"] + "?" + urlencode({"ws.op": op, "ws.size": 100}))


def binary_health(source: dict, arches: set[str], *, now=None) -> tuple[str, list[str]]:
    """Return ready, pending, pending_failed or failed; allow 24h publishing grace."""
    if not arches:
        raise ValueError("No eligible enabled architectures")
    if source["status"] == "Pending":
        return "pending", ["source publication pending"]
    now = now or datetime.now(timezone.utc)
    date = source.get("date_published") or source.get("date_created")
    if not date:
        raise ValueError("No source publication date")
    recent = now - datetime.fromisoformat(date.replace("Z", "+00:00")) < timedelta(hours=24)
    builds = {b["arch_tag"]: b["buildstate"] for b in source_collection(source, "getBuilds")}
    binaries = {}
    for binary in source_collection(source, "getPublishedBinaries"):
        if (binary.get("binary_package_version") != source["source_package_version"]
                or binary.get("status") not in {"Published", "Pending"}):
            continue
        name = binary.get("binary_package_name", "")
        component = next((p for p in CORE if name == p or
                          (p.startswith("lib") and re.fullmatch(re.escape(p) + r"[0-9]+", name))), None)
        if component is None:
            continue
        arch = binary["distro_arch_series_link"].rstrip("/").rsplit("/", 1)[-1]
        packages = binaries.setdefault(arch, {})
        if packages.get(component) != "Published":
            packages[component] = binary["status"]
    problems, waiting, ready = [], [], []
    for arch in sorted(arches):
        state = builds.get(arch)
        published = binaries.get(arch, {})
        missing = [p for p in CORE if published.get(p) != "Published"]
        detail = ", ".join(missing)
        if state is not None and state not in PENDING | {"Successfully built"}:
            problems.append(f"{arch}: {state}; missing: {detail or 'none'}")
        elif state in PENDING:
            waiting.append(f"{arch}: {state} / binary pending; missing: {detail or 'none'}")
        elif not missing:
            ready.append(f"{arch}: all {len(CORE)} core binaries published")
        elif recent or any(published.get(p) == "Pending" for p in missing):
            waiting.append(f"{arch}: {state or 'waiting for build'} / binary pending; missing: {detail}")
        else:
            problems.append(f"{arch}: {state or 'no build'} / binary missing: {detail}")
    if problems:
        return ("pending_failed" if waiting else "failed"), problems + waiting + ready
    if waiting:
        return "pending", waiting + ready
    return "ready", ready

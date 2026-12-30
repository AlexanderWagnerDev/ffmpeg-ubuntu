"""Read Launchpad publication and build state without credentials or mutations."""
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from check_launchpad import archive_url, collection, fetch_json
from release_plan import newest

OWNER = "alexanderwagnerdev"
ARCHIVE = "ffmpeg"
SUPPORTED = {"amd64", "amd64v3", "arm64", "armhf", "ppc64el", "riscv64", "s390x"}
PENDING = {"Needs building", "Currently building", "Uploading build",
           "Gathering build output", "Cancelling build"}


def enabled_arches() -> set[str]:
    archive = fetch_json(archive_url(OWNER, ARCHIVE))
    result = {entry["name"] for entry in collection(archive["processors_collection_link"])}
    if result - SUPPORTED:
        print(f"::warning::Ignoring processors outside supported PPA targets: {sorted(result - SUPPORTED)}")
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
        if (binary.get("binary_package_name") != "ffmpeg"
                or binary.get("binary_package_version") != source["source_package_version"]
                or binary.get("status") not in {"Published", "Pending"}):
            continue
        arch = binary["distro_arch_series_link"].rstrip("/").rsplit("/", 1)[-1]
        if binaries.get(arch) != "Published":
            binaries[arch] = binary["status"]
    problems, waiting = [], []
    for arch in sorted(arches):
        state = builds.get(arch)
        if state is not None and state not in PENDING | {"Successfully built"}:
            problems.append(f"{arch}: {state}")
        elif state in PENDING:
            waiting.append(f"{arch}: {state} / binary pending")
        elif binaries.get(arch) == "Published":
            continue
        elif binaries.get(arch) == "Pending" or recent:
            waiting.append(f"{arch}: {state or 'waiting for build'} / binary pending")
        else:
            problems.append(f"{arch}: {state or 'no build'} / binary missing")
    if problems:
        return ("pending_failed" if waiting else "failed"), problems + waiting
    if waiting:
        return "pending", waiting
    return "ready", ["all enabled architecture binaries published"]

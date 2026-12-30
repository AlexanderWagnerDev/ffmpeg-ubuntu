#!/usr/bin/env python3
"""Report recent Canonical OSV advisories as review leads, not PPA CVE verdicts."""
import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

ECOSYSTEMS = ("Ubuntu:24.04:LTS", "Ubuntu:26.04:LTS", "Ubuntu:26.10")
API = "https://api.osv.dev/v1/query"
IDENTIFIER = re.compile(r"(?:UBUNTU-CVE-[0-9]{4}-[0-9]+|USN-[0-9]+-[0-9]+)")


def query(ecosystem: str) -> list[dict]:
    records = []
    token = ""
    for _ in range(10):
        payload = {"package": {"name": "ffmpeg", "ecosystem": ecosystem}}
        if token:
            payload["page_token"] = token
        request = Request(API, data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"}, method="POST")
        with urlopen(request, timeout=60) as response:
            data = response.read(32 * 1024 * 1024 + 1)
        if len(data) > 32 * 1024 * 1024:
            raise RuntimeError("OSV response exceeds size limit")
        body = json.loads(data)
        if not isinstance(body, dict) or not isinstance(body.get("vulns", []), list):
            raise ValueError("Invalid OSV response")
        records.extend(body.get("vulns", []))
        token = body.get("next_page_token", "")
        if not token:
            return records
    raise RuntimeError("OSV pagination exceeded limit")


def recent_advisories(records: list[dict], now: datetime) -> list[tuple[str, str]]:
    cutoff = now - timedelta(days=30)
    found = {}
    for item in records:
        identifier = item.get("id", "")
        if not IDENTIFIER.fullmatch(identifier) or item.get("withdrawn"):
            continue
        modified = item.get("modified") or item.get("published")
        if not modified:
            continue
        date = datetime.fromisoformat(modified.replace("Z", "+00:00"))
        if date >= cutoff:
            found[identifier] = max(date, found.get(identifier, cutoff))
    return [(identifier, stamp.date().isoformat())
            for identifier, stamp in sorted(found.items(), key=lambda entry: (entry[1], entry[0]), reverse=True)]


def main():
    rows = ["### Ubuntu FFmpeg security advisories (last 30 days)", "",
            "Review leads from Canonical OSV data; not a vulnerability assessment of the custom latest-stable PPA.", "",
            "| Release | Advisory | Updated |", "| --- | --- | --- |"]
    now = datetime.now(timezone.utc)
    for ecosystem in ECOSYSTEMS:
        advisories = recent_advisories(query(ecosystem), now)
        if not advisories:
            rows.append(f"| {ecosystem} | None returned for this period | - |")
        for identifier, modified in advisories:
            url = (f"https://ubuntu.com/security/notices/{identifier}" if identifier.startswith("USN-")
                   else f"https://ubuntu.com/security/{identifier.removeprefix('UBUNTU-')}")
            print(f"{ecosystem}: {identifier} updated {modified} — {url}")
            rows.append(f"| {ecosystem} | [{identifier}]({url}) | {modified} |")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write("\n".join(rows) + "\n")


if __name__ == "__main__":
    main()

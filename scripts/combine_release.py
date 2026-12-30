#!/usr/bin/env python3
"""Combine independent channel decisions into a single, monotonic build plan."""
import json
import os

from architectures import SERIES, build_matrices
from release_plan import newest


def combine(base, minimum, pages=None, ppa=None, force=False):
    bases = [base]
    revisions = dict.fromkeys(SERIES, minimum)
    targets = []
    for channel in (pages, ppa):
        if channel is None:
            continue
        bases.append(channel["base"])
        values = channel["revisions"]
        if set(values) != set(SERIES) or any(type(v) is not int or v < 1 for v in values.values()):
            raise ValueError("Invalid channel revision map")
        for series in SERIES:
            revisions[series] = max(revisions[series], values[series])
    selected_base = newest(bases)
    if ppa is not None:
        targets = ppa["targets"]
        recoveries = ppa["recoveries"]
        if not set(recoveries) <= set(targets) <= set(SERIES):
            raise ValueError("Invalid PPA target selection")
        # A first upload must not consume its odd recovery slot, including
        # when Pages has a higher revision for this individual suite.
        new_base = selected_base != ppa["base"]
        for series in set(targets) - (set() if new_base else set(recoveries)):
            revisions[series] += revisions[series] % 2
        if force:
            # Newly forced uploads also need an unused recovery slot. Keep an
            # already-published odd recovery unchanged for the duplicate guard.
            for series in set(SERIES) - set(targets):
                if new_base or revisions[series] > ppa["revisions"][series]:
                    revisions[series] += revisions[series] % 2
            targets = list(SERIES)
    return {"base": selected_base, "revisions": revisions, "ppa_targets": targets}


def main():
    def channel(name):
        if os.environ[f"{name}_CHECK"] != "success":
            return None
        return {"base": os.environ[f"{name}_BASE"],
                "revisions": json.loads(os.environ[f"{name}_REVISIONS"])}

    pages, ppa = channel("PAGES"), channel("PPA")
    if ppa is not None:
        ppa.update(targets=json.loads(os.environ["PPA_TARGETS"]),
                   recoveries=json.loads(os.environ["PPA_RECOVERIES"]))
    result = combine(os.environ["BASE"], int(os.environ["REVISION"]), pages, ppa,
                     os.environ["FORCE"] == "true")
    pages_required = pages is not None and (os.environ["PAGES_UPDATE"] == "true" or os.environ["FORCE"] == "true")
    enabled = json.loads(os.environ["PPA_ENABLED_ARCHES"]) if ppa is not None else []
    result.update(build_matrices(pages_required, result["ppa_targets"], enabled))
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as handle:
        for key, value in result.items():
            value = value if isinstance(value, str) else json.dumps(value, separators=(",", ":"))
            print(f"{key}={value}")
            handle.write(f"{key}={value}\n")


if __name__ == "__main__":
    main()

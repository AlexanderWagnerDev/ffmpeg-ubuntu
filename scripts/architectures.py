"""Ubuntu architecture policy shared by planning and Launchpad monitoring."""
SERIES = ("noble", "resolute", "stonking")
NATIVE = {"amd64": "ubuntu-latest", "arm64": "ubuntu-26.04-arm"}
EXTRA = ("amd64v3", "armhf", "ppc64el", "riscv64", "s390x")
SUPPORTED = set(NATIVE) | set(EXTRA)


def eligible_arches(series):
    if series not in SERIES:
        raise ValueError(f"Unknown Ubuntu suite: {series}")
    return SUPPORTED - ({"amd64v3"} if series == "noble" else set())


def build_matrices(pages, ppa_targets, enabled):
    if not set(ppa_targets) <= set(SERIES) or not set(enabled) <= SUPPORTED:
        raise ValueError("Invalid architecture or suite selection")
    suites = list(SERIES) if pages else [s for s in SERIES if s in ppa_targets]
    native = [{"series": s, "arch": a, "runner": runner}
              for s in suites for a, runner in NATIVE.items()]
    # AMD64/ARM64 dependencies are checked by the native builds. All other
    # intended targets get separate checks, including currently disabled ones.
    extra = [{"series": s, "arch": a, "required": a in enabled}
             for s in SERIES if s in ppa_targets
             for a in EXTRA if a in eligible_arches(s)]
    return {"build_suites": suites, "native_matrix": native, "ppa_matrix": extra}

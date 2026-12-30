#!/usr/bin/env bash
set -euo pipefail

# Resolve FFmpeg's declared source build dependencies using the TARGET Ubuntu
# release, not the GitHub runner's OS. This is not a full binary build.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SERIES="${1:-}"
ARCH="${2:-$(dpkg --print-architecture)}"
# shellcheck source=scripts/ubuntu-target.sh
source "$ROOT/scripts/ubuntu-target.sh"
command -v docker >/dev/null || { echo "Docker is required" >&2; exit 2; }
SOURCE_DIR="$ROOT/dist/$SERIES"
shopt -s nullglob
dsc=("$SOURCE_DIR"/ffmpeg_*.dsc)
[[ "${#dsc[@]}" -eq 1 ]] || { echo "Expected one source .dsc in $SOURCE_DIR" >&2; exit 1; }

# No Debian binaries are introduced; only the target Ubuntu archive is used.
docker run --rm --platform "$PLATFORM" --volume "$SOURCE_DIR:/sources:ro" \
  --env "TARGET_ARCH=$ARCH" --env "TARGET_ABI=$TARGET_ABI" "ubuntu:$RELEASE" \
  bash -euo pipefail -c "$TARGET_SETUP"'
    export DEBIAN_FRONTEND=noninteractive
    apt-get install -y --no-install-recommends dpkg-dev
    apt-get -s install build-essential fakeroot ca-certificates
    apt-get -s --build-profiles=noudeb,derivative.ubuntu build-dep /sources/ffmpeg_*.dsc
  '

#!/usr/bin/env bash
set -euo pipefail

# Build actual Ubuntu .deb files in the requested target Ubuntu container.
# This process executes packaging scripts: do not inject signing credentials.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SERIES="${1:-}"
ARCH="${2:-}"
# shellcheck source=scripts/ubuntu-target.sh
source "$ROOT/scripts/ubuntu-target.sh"
if [[ "$(uname -m)" != "$HOST_ARCH" && "${FFMPEG_ALLOW_EMULATION:-0}" != 1 ]]; then
  echo "Wrong host architecture for $ARCH; use a native runner or opt into emulation" >&2
  exit 2
fi
command -v docker >/dev/null || { echo "Docker is required" >&2; exit 2; }
SOURCE_DIR="$ROOT/dist/$SERIES"
OUTPUT_DIR="$ROOT/binaries/$SERIES/$ARCH"
shopt -s nullglob
dsc=("$SOURCE_DIR"/ffmpeg_*.dsc)
[[ "${#dsc[@]}" -eq 1 ]] || { echo "Expected exactly one FFmpeg .dsc" >&2; exit 1; }
mkdir -p "$OUTPUT_DIR"
[[ -z "$(find "$OUTPUT_DIR" -mindepth 1 -print -quit)" ]] || {
  echo "Output directory must be empty" >&2; exit 1;
}

docker run --rm --platform "$PLATFORM" \
  --mount "type=bind,src=$SOURCE_DIR,dst=/sources,readonly" \
  --mount "type=bind,src=$OUTPUT_DIR,dst=/output" \
  --env DEBIAN_FRONTEND=noninteractive \
  --env "TARGET_ARCH=$ARCH" --env "TARGET_ABI=$TARGET_ABI" \
  --env "FFMPEG_PPA_BUILD=${FFMPEG_ALLOW_EMULATION:-0}" \
  "ubuntu:$RELEASE" bash -euo pipefail -c "$TARGET_SETUP"'
    apt-get install -y --no-install-recommends build-essential fakeroot dpkg-dev ca-certificates
    if [[ "$FFMPEG_PPA_BUILD" == 1 ]]; then
      export DEB_BUILD_PROFILES="noudeb derivative.ubuntu"
      apt-get --build-profiles=noudeb,derivative.ubuntu build-dep -y /sources/ffmpeg_*.dsc
    else
      apt-get build-dep -y /sources/ffmpeg_*.dsc
    fi
    if [[ "$TARGET_ARCH" == amd64v3 ]]; then
      export DEB_CFLAGS_MAINT_APPEND="-march=x86-64-v3"
      export DEB_CXXFLAGS_MAINT_APPEND="-march=x86-64-v3"
    fi
    mkdir -p /work
    dpkg-source -x /sources/ffmpeg_*.dsc /work/ffmpeg
    cd /work/ffmpeg
    # Low parallelism avoids overwhelming constrained GitHub runners.
    dpkg-buildpackage --build=binary --unsigned-source --unsigned-changes -j2
    packages=(/work/*.deb)
    if [[ ${#packages[@]} -eq 0 ]]; then
      echo "FFmpeg produced no binary .deb packages" >&2
      exit 1
    fi
    cp -- "${packages[@]}" /output/
  '

packages=("$OUTPUT_DIR"/*.deb)
[[ "${#packages[@]}" -gt 0 ]] || { echo "No .deb files produced" >&2; exit 1; }
for deb in "${packages[@]}"; do
  pkgarch="$(dpkg-deb -f "$deb" Architecture)"
  [[ "$pkgarch" == "$TARGET_ABI" || "$pkgarch" == all ]] || {
    echo "Unexpected architecture $pkgarch in $deb" >&2; exit 1;
  }
done
echo "Created ${#packages[@]} FFmpeg binary packages for $SERIES/$ARCH"

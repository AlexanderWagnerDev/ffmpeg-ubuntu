#!/usr/bin/env bash
set -euo pipefail

# Test apt dependency resolution and basic runtime behavior in a clean
# target Ubuntu container, before any package is allowed into the public repo.
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SERIES="${1:-}"
ARCH="${2:-}"
# shellcheck source=scripts/ubuntu-target.sh
source "$ROOT/scripts/ubuntu-target.sh"
if [[ "$(uname -m)" != "$HOST_ARCH" && "${FFMPEG_ALLOW_EMULATION:-0}" != 1 ]]; then
  echo "Wrong host architecture for $ARCH; use a native runner or opt into emulation" >&2
  exit 2
fi
BINARIES="$ROOT/binaries/$SERIES/$ARCH"
shopt -s nullglob
packages=("$BINARIES"/*.deb)
[[ "${#packages[@]}" -gt 0 ]] || { echo "No binary packages to test" >&2; exit 1; }

docker run --rm --platform "$PLATFORM" \
  --mount "type=bind,src=$BINARIES,dst=/packages,readonly" \
  --env DEBIAN_FRONTEND=noninteractive \
  --env "TARGET_ARCH=$ARCH" --env "TARGET_ABI=$TARGET_ABI" \
  "ubuntu:$RELEASE" bash -euo pipefail -c "$TARGET_SETUP"'
    apt-get install -y --no-install-recommends dpkg-dev binutils
    mkdir -p /tmp/aptrepo
    cp /packages/*.deb /tmp/aptrepo/
    cd /tmp/aptrepo
    dpkg-scanpackages . /dev/null > Packages
    printf "deb [trusted=yes] file:/tmp/aptrepo ./\n" > /etc/apt/sources.list.d/ffmpeg-local.list
    apt-get update -qq
    version="$(dpkg-deb -f "$(find /packages -maxdepth 1 -name "ffmpeg_*.deb" -print -quit)" Version)"
    test -n "$version"
    apt-get install -y --no-install-recommends "ffmpeg=$version" "ffplay=$version"
    [[ "$(dpkg-query -W -f="\${Version}" ffmpeg)" == "$version" ]]
    ffmpeg -hide_banner -version | grep -Eq "^ffmpeg version (n)?[0-9]+\."
    ffprobe -hide_banner -version | grep -Eq "^ffprobe version (n)?[0-9]+\."
    ffplay -hide_banner -version | grep -Eq "^ffplay version (n)?[0-9]+\."
    ffmpeg -hide_banner -loglevel error -f lavfi -i "sine=frequency=440:duration=0.1" \
      -ac 1 -ar 8000 -f wav -y /tmp/smoke.wav
    test -s /tmp/smoke.wav
    # Check all installed ELF files belonging to the locally built packages,
    # not only binaries whose startup tests happen to exercise their libraries.
    checked=0
    for deb in /packages/*.deb; do
      package="$(dpkg-deb -f "$deb" Package)"
      if [[ "$(dpkg-query -W -f="\${db:Status-Status}" "$package" 2>/dev/null || true)" != "installed" ]]; then
        continue
      fi
      while IFS= read -r path; do
        [[ -f "$path" ]] || continue
        readelf -h "$path" >/dev/null 2>&1 || continue
        if [[ "$(readelf -d "$path" 2>/dev/null)" != *"(NEEDED)"* ]]; then
          continue
        fi
        if ! libraries="$(ldd "$path" 2>&1)"; then
          echo "Unable to resolve shared libraries for $package: $path" >&2
          echo "$libraries" >&2
          exit 1
        fi
        if [[ "$libraries" == *"not found"* ]]; then
          echo "Missing shared libraries in $package: $path" >&2
          echo "$libraries" >&2
          exit 1
        fi
        checked=$((checked + 1))
      done < <(dpkg -L "$package")
    done
    [[ "$checked" -gt 0 ]] || { echo "No installed ELF files were checked" >&2; exit 1; }
    echo "Verified shared libraries for $checked installed ELF files"
  '

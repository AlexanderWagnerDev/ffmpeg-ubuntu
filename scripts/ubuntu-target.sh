#!/usr/bin/env bash
# shellcheck disable=SC2034
# Shared container target policy. The calling script supplies SERIES and ARCH.
case "$SERIES" in
  noble) RELEASE=24.04 ;;
  resolute) RELEASE=26.04 ;;
  stonking) RELEASE=26.10 ;;
  *) echo "Unsupported Ubuntu suite: $SERIES" >&2; exit 2 ;;
esac
TARGET_ABI="$ARCH"
case "$ARCH" in
  amd64) PLATFORM=linux/amd64; HOST_ARCH=x86_64 ;;
  amd64v3)
    [[ "$SERIES" != noble ]] || { echo "amd64v3 is unavailable on Noble" >&2; exit 2; }
    PLATFORM=linux/amd64; HOST_ARCH=x86_64; TARGET_ABI=amd64 ;;
  arm64) PLATFORM=linux/arm64; HOST_ARCH=aarch64 ;;
  armhf) PLATFORM=linux/arm/v7; HOST_ARCH=armv7l ;;
  ppc64el) PLATFORM=linux/ppc64le; HOST_ARCH=ppc64le ;;
  riscv64) PLATFORM=linux/riscv64; HOST_ARCH=riscv64 ;;
  s390x) PLATFORM=linux/s390x; HOST_ARCH=s390x ;;
  *) echo "Unsupported Ubuntu architecture: $ARCH" >&2; exit 2 ;;
esac
# Reused in the target container before APT access. Fail if Docker selected
# the wrong ABI rather than accidentally validating the runner architecture.
# shellcheck disable=SC2016
TARGET_SETUP='
  actual="$(dpkg --print-architecture)"
  if [[ "$actual" != "$TARGET_ABI" ]]; then
    echo "Expected Debian ABI $TARGET_ABI, got $actual" >&2
    exit 1
  fi
  if [[ "$TARGET_ARCH" == amd64v3 ]]; then
    printf "APT::Architecture-Variants \"amd64v3\";\n" > /etc/apt/apt.conf.d/99enable-amd64v3
  fi
  apt-get -o APT::Update::Error-Mode=any update -qq
  if [[ "$TARGET_ARCH" == amd64v3 ]]; then
    apt-get indextargets --format "\$(ARCHITECTURE)" "Identifier: Packages" > /tmp/ffmpeg-index-arches
    grep -Fxq amd64v3 /tmp/ffmpeg-index-arches || {
      echo "APT did not load amd64v3 package indexes" >&2; exit 1;
    }
  fi
'

#!/bin/sh
# Use an extracted SDK matching the router release and target.
set -eu
sdk=${1:?Usage: scripts/build-sdk.sh /absolute/path/to/openwrt-sdk}
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
case "$sdk" in /*) ;; *) echo 'SDK path must be absolute' >&2; exit 2;; esac
[ -f "$sdk/include/package.mk" ] || { echo 'Not an OpenWrt SDK' >&2; exit 2; }
if [ -e "$sdk/package/deco-monitor" ] && [ "$(readlink "$sdk/package/deco-monitor")" != "$repo" ]; then
    echo 'SDK package/deco-monitor already exists' >&2
    exit 2
fi
ln -sfn "$repo" "$sdk/package/deco-monitor"
cd "$sdk"
./scripts/feeds update base packages
./scripts/feeds install python3 python3-cryptodome rpcd uci
printf '\nCONFIG_PACKAGE_deco-monitor=m\n' >> .config
make defconfig
make package/deco-monitor/clean package/deco-monitor/compile V=s NO_DEPS=1
mkdir -p "$repo/dist"
version=$(sed -n 's/^PKG_VERSION:=//p' "$repo/Makefile")
release=$(sed -n 's/^PKG_RELEASE:=//p' "$repo/Makefile")
find bin/packages -type f -name "deco-monitor-$version-r$release.apk" -exec cp '{}' "$repo/dist/" \;
cd "$repo/dist"
sha256sum "deco-monitor-$version-r$release.apk" > SHA256SUMS

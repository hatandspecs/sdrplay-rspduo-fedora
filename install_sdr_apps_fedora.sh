#!/usr/bin/env bash
# install_sdr_apps_fedora.sh -- install SoapySDR, the SDRplay driver for it,
# and SDR++ from the Fedora repositories, and connect them to the RSPduo.
#
# Fedora packages SDR++ (sdrpp), Gqrx and SDRangel, but builds none of them
# with SDRplay support, because the SDRplay API is closed source. SDR++ and
# Gqrx (not installed here: dnf install gqrx) both reach radios through
# SoapySDR, so this script builds the
# SoapySDRPlay3 driver against Fedora's system SoapySDR and installs it under
# /usr/local, where Fedora's SoapySDR searches
# (/usr/local/lib64/SoapySDR/modules0.8). Nothing dnf owns is overwritten.
#
# This is separate from the conda-env driver that install_sdrplay_fedora.sh
# builds for the spectrum viewer: SoapySDR loads modules only from its own
# install root, so the env and the system each need their own copy.
#
# Prerequisite: the SDRplay API and its service, from
#   ./install_sdrplay_fedora.sh
#
# Usage:
#   ./install_sdr_apps_fedora.sh              install, build, test
#   ./install_sdr_apps_fedora.sh --test-only  test only
#   SOAPY_REF=master ./install_sdr_apps_fedora.sh   build another ref
#
# Run as the normal user; it calls sudo for dnf and the final install.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOAPY_REPO=https://github.com/pothosware/SoapySDRPlay3
SOAPY_REF="${SOAPY_REF:-soapy-sdrplay3-0.5.3}"
SRC="$HERE/build/SoapySDRPlay3-system"
PACKAGES=(sdrpp SoapySDR SoapySDR-devel cmake gcc-c++ git)
MODULE_DIR=/usr/local/lib64/SoapySDR/modules0.8
RSPDUO_USB=1df7:3020

# Build with Fedora's toolchain and SoapySDR only. With conda on the PATH,
# CMake would find the env's SoapySDR config and compilers instead.
export PATH=/usr/bin:/usr/sbin
unset CONDA_PREFIX CMAKE_PREFIX_PATH PKG_CONFIG_PATH CC CXX LD_LIBRARY_PATH

TEST_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --test-only) TEST_ONLY=1 ;;
        -h|--help) sed -n '2,25p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 1 ;;
    esac
done

FAILS=0
step() { printf '\n== %s\n' "$*"; }
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; FAILS=$((FAILS + 1)); }
skip() { printf '  SKIP  %s\n' "$*"; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

step "Preflight"
[ "$(id -u)" -ne 0 ] || die "run as your normal user, not root"
[ -f /usr/local/include/sdrplay_api.h ] && [ -e /usr/local/lib/libsdrplay_api.so.3 ] \
    || die "SDRplay API not installed; run ./install_sdrplay_fedora.sh first"
echo "  SDRplay API present; SoapySDRPlay3 ref: $SOAPY_REF"

if [ "$TEST_ONLY" -eq 0 ]; then
    step "1. Fedora packages: ${PACKAGES[*]}"
    sudo dnf install -y "${PACKAGES[@]}"

    step "2. SoapySDRPlay3 ($SOAPY_REF) against the system SoapySDR"
    mkdir -p "$HERE/build"
    [ -d "$SRC/.git" ] || git clone -q "$SOAPY_REPO" "$SRC"
    git -C "$SRC" fetch -q --tags origin
    git -C "$SRC" checkout -q "$SOAPY_REF"
    [ "$SOAPY_REF" = master ] && git -C "$SRC" pull -q --ff-only origin master
    echo "  source at $(git -C "$SRC" describe --tags --always)"
    rm -rf "$SRC/build"
    cmake -S "$SRC" -B "$SRC/build" -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX=/usr/local -DCMAKE_INSTALL_LIBDIR=lib64 \
        -DLIBSDRPLAY_INCLUDE_DIRS=/usr/local/include \
        -DLIBSDRPLAY_LIBRARIES=/usr/local/lib/libsdrplay_api.so.3 >/dev/null
    cmake --build "$SRC/build" -j"$(nproc)" >/dev/null
    sudo cmake --install "$SRC/build" | grep -v Up-to-date || true
    # Files under /usr/local inherit lib_t; restorecon makes sure of it.
    command -v restorecon >/dev/null && sudo restorecon -R /usr/local/lib64/SoapySDR || true
fi

step "3. SDR++ SoapySDR source"
# Fedora's sdrpp ships soapy_source.so but its default config never loads
# it, so SoapySDR is missing from SDR++'s Source list (2026-12-19).
if [ -f "${XDG_CONFIG_HOME:-$HOME/.config}/sdrpp/config.json" ]; then
    "$HERE/sdrpp_enable_soapy.sh" || echo "  close SDR++, then run $HERE/sdrpp_enable_soapy.sh"
else
    echo "  SDR++ has no config yet: start sdrpp once, close it, then run"
    echo "  $HERE/sdrpp_enable_soapy.sh"
fi

step "Tests"
for p in sdrpp; do
    if rpm -q "$p" >/dev/null 2>&1; then pass "$(rpm -q "$p")"; else fail "$p not installed"; fi
done
if systemctl is-active --quiet sdrplay; then
    pass "sdrplay service active"
else
    fail "sdrplay service not active (sudo systemctl restart sdrplay)"
fi
if ls "$MODULE_DIR"/libsdrPlaySupport.so >/dev/null 2>&1; then
    pass "driver installed: $MODULE_DIR/libsdrPlaySupport.so"
else
    fail "driver not found in $MODULE_DIR"
fi
if SoapySDRUtil --info 2>/dev/null | grep -q 'factories.*sdrplay'; then
    pass "system SoapySDR loads the sdrplay driver"
else
    fail "system SoapySDR does not list the sdrplay driver"
fi
if ! lsusb -d "$RSPDUO_USB" >/dev/null 2>&1; then
    skip "no RSPduo on USB; plug it in and rerun with --test-only"
else
    found="$(SoapySDRUtil --find=driver=sdrplay 2>&1 || true)"
    sed 's/^/  | /' <<<"$found"
    if grep -q 'driver = sdrplay' <<<"$found"; then
        pass "system SoapySDR finds the RSPduo"
    else
        fail "system SoapySDR does not find the RSPduo (replug, or sudo systemctl restart sdrplay)"
    fi
fi

step "Summary"
if [ "$FAILS" -eq 0 ]; then
    echo "  all checks passed"
    echo "  SDR++: sdrpp     (Source: SoapySDR, device: an RSPduo entry)"
else
    echo "  $FAILS check(s) failed"
fi
exit $(( FAILS > 0 ))

#!/usr/bin/env bash
# install_sdrplay_fedora.sh -- install the SDRplay API and the SoapySDR
# driver for the RSPduo on Fedora, then test the stack.
#
# What it does, in order:
#   1. Installs the SDRplay API 3.15 system-wide with SDRplay's own installer
#      (interactive: license, then default paths). The installer reads the
#      architecture from dpkg, which Fedora lacks; a temporary dpkg stand-in
#      answers that one question.
#   2. Labels the API service for SELinux and restarts it.
#   3. Creates or updates the conda env from environment.yaml (SoapySDR,
#      compilers, Python packages).
#   4. Builds SoapySDRPlay3 and installs it into the env (no sudo).
#   5. Tests: service, library, SoapySDR driver, USB, the C self-test
#      (single then dual tuner), SoapySDR enumeration, a Python capture.
#      The hardware tests are skipped, not failed, when no RSPduo is plugged in.
#
# Usage:
#   ./install_sdrplay_fedora.sh              install what is missing, then test
#   ./install_sdrplay_fedora.sh --test-only  run the tests only
#   ./install_sdrplay_fedora.sh --reinstall  rerun the API installer and rebuild
#   ./install_sdrplay_fedora.sh --system-only  API, SELinux and the C self-test
#       only: no conda env, no conda driver, no Python test. Enough for SDR++
#       and Gqrx, which install_sdr_apps_fedora.sh sets up next.
#   SOAPY_REF=master ./install_sdrplay_fedora.sh   build a different
#       SoapySDRPlay3 ref (master carries sample-aligned dual-tuner streams)
#
# Run as the normal user; it calls sudo where it needs root.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_FILE="$HERE/refs/SDRplay_RSP_API-Linux-3.15.2.run"
RUN_SHA256="3a97ca764263bbe76fb0f2220e6408942357e8864c19e1408a6d6987af382fe3"
API_LIB=/usr/local/lib/libsdrplay_api.so.3.15
SOAPY_REPO=https://github.com/pothosware/SoapySDRPlay3
SOAPY_REF="${SOAPY_REF:-soapy-sdrplay3-0.5.3}"
BUILD_DIR="$HERE/build"
ENV_NAME="$(sed -n 's/^name:[[:space:]]*//p' "$HERE/environment.yaml")"
RSPDUO_USB=1df7:3020

TEST_ONLY=0
REINSTALL=0
SYSTEM_ONLY=0
for arg in "$@"; do
    case "$arg" in
        --test-only) TEST_ONLY=1 ;;
        --reinstall) REINSTALL=1 ;;
        --system-only) SYSTEM_ONLY=1 ;;
        -h|--help) sed -n '2,28p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 1 ;;
    esac
done

FAILS=0
step() { printf '\n== %s\n' "$*"; }
pass() { printf '  PASS  %s\n' "$*"; }
fail() { printf '  FAIL  %s\n' "$*"; FAILS=$((FAILS + 1)); }
skip() { printf '  SKIP  %s\n' "$*"; }
die()  { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

in_env() { conda run --no-capture-output -n "$ENV_NAME" "$@"; }

# ---------------------------------------------------------------- preflight
step "Preflight"
[ "$(id -u)" -ne 0 ] || die "run as your normal user, not root (sudo is called where needed)"
[ "$(uname -m)" = x86_64 ] || die "this script handles x86_64 only (found $(uname -m))"
grep -q '^ID=fedora' /etc/os-release || echo "  note: not Fedora; continuing anyway"
if [ "$SYSTEM_ONLY" -eq 0 ]; then
    command -v conda >/dev/null || die "conda not found (or use --system-only)"
    [ -n "$ENV_NAME" ] || die "could not read the env name from environment.yaml"
fi
for t in lsusb systemctl sha256sum; do
    command -v "$t" >/dev/null || die "$t not found (dnf install usbutils systemd coreutils)"
done
if [ "$SYSTEM_ONLY" -eq 1 ]; then
    echo "  system only: API, SELinux, C self-test (no conda)"
else
    echo "  env: $ENV_NAME   SoapySDRPlay3 ref: $SOAPY_REF"
fi

# ---------------------------------------------------------------- install
if [ "$TEST_ONLY" -eq 0 ]; then

    step "1. SDRplay API 3.15 (system-wide)"
    if [ -f "$API_LIB" ] && systemctl list-unit-files sdrplay.service >/dev/null 2>&1 \
        && [ "$REINSTALL" -eq 0 ]; then
        echo "  already installed ($API_LIB); --reinstall to run the installer again"
    else
        [ -f "$RUN_FILE" ] || die "installer not found: $RUN_FILE"
        echo "$RUN_SHA256  $RUN_FILE" | sha256sum -c --quiet - \
            || die "installer checksum mismatch"
        echo "  checksum OK"
        echo "  The installer is interactive:"
        echo "    RETURN to show the license, q to leave the pager, y to accept,"
        echo "    then y to accept the default install locations."
        shim="$(mktemp -d)"
        trap 'rm -rf "$shim"' EXIT
        cat > "$shim/dpkg" <<'EOF'
#!/bin/sh
# Stand-in for the one dpkg call the SDRplay installer makes.
if [ "$1" = "--print-architecture" ]; then echo amd64; exit 0; fi
echo "dpkg stand-in: unsupported call: $*" >&2; exit 1
EOF
        chmod +x "$shim/dpkg"
        (cd "$shim" && PATH="$shim:$PATH" sh "$RUN_FILE")
        rm -rf "$shim"; trap - EXIT
        [ -f "$API_LIB" ] || die "installer finished but $API_LIB is missing"
    fi

    step "2. SELinux label for the API service"
    if command -v getenforce >/dev/null && [ "$(getenforce)" != Disabled ]; then
        command -v semanage >/dev/null \
            || sudo dnf install -y policycoreutils-python-utils
        # bin_t: systemd runs it as an ordinary unconfined service.
        sudo semanage fcontext -a -t bin_t '/opt/sdrplay_api(/.*)?' 2>/dev/null \
            || sudo semanage fcontext -m -t bin_t '/opt/sdrplay_api(/.*)?'
        sudo restorecon -R /opt/sdrplay_api
        ls -Z /opt/sdrplay_api/sdrplay_apiService | sed 's/^/  /'
    else
        echo "  SELinux disabled; nothing to do"
    fi
    sudo systemctl daemon-reload
    sudo systemctl enable sdrplay >/dev/null 2>&1 || true
    sudo systemctl restart sdrplay

  if [ "$SYSTEM_ONLY" -eq 0 ]; then
    step "3. Conda env '$ENV_NAME'"
    envs="$(conda env list | awk '{print $1}')"
    if grep -qx "$ENV_NAME" <<<"$envs"; then
        conda env update -q -n "$ENV_NAME" -f "$HERE/environment.yaml"
    else
        conda env create -q -f "$HERE/environment.yaml"
    fi

    step "4. SoapySDRPlay3 ($SOAPY_REF) into the env"
    mkdir -p "$BUILD_DIR"
    src="$BUILD_DIR/SoapySDRPlay3"
    if [ ! -d "$src/.git" ]; then
        git clone -q "$SOAPY_REPO" "$src"
    fi
    git -C "$src" fetch -q --tags origin
    git -C "$src" checkout -q "$SOAPY_REF"
    [ "$SOAPY_REF" = master ] && git -C "$src" pull -q --ff-only origin master
    echo "  source at $(git -C "$src" describe --tags --always)"
    rm -rf "$src/build"
    in_env bash -c "cmake -S '$src' -B '$src/build' -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_INSTALL_PREFIX=\"\$CONDA_PREFIX\" \
        -DLIBSDRPLAY_INCLUDE_DIRS=/usr/local/include \
        -DLIBSDRPLAY_LIBRARIES=/usr/local/lib/libsdrplay_api.so.3 >/dev/null \
        && cmake --build '$src/build' -j\"\$(nproc)\" >/dev/null \
        && cmake --install '$src/build' | grep -v Up-to-date"
  fi
fi

# ---------------------------------------------------------------- tests
step "Tests: software"
if systemctl is-active --quiet sdrplay; then
    pass "sdrplay service active"
else
    fail "sdrplay service not active: journalctl -u sdrplay -b; sudo ausearch -m avc -ts recent"
fi
ldcache="$(ldconfig -p)"
if grep -q 'libsdrplay_api.so.3 ' <<<"$ldcache"; then
    pass "libsdrplay_api.so.3 in the linker cache"
else
    fail "libsdrplay_api.so.3 not in the linker cache (sudo ldconfig)"
fi
if [ "$SYSTEM_ONLY" -eq 1 ]; then
    skip "conda env driver (--system-only)"
elif grep -q 'factories.*sdrplay' <<<"$(in_env SoapySDRUtil --info 2>/dev/null || true)"; then
    pass "SoapySDR in '$ENV_NAME' loads the sdrplay driver"
else
    fail "SoapySDR does not list the sdrplay driver (rerun without --test-only)"
fi

selftest="$BUILD_DIR/sdrplay_selftest"
mkdir -p "$BUILD_DIR"
if [ "$SYSTEM_ONLY" -eq 1 ]; then cc_run() { env -u CC PATH=/usr/bin:/usr/sbin "$@"; }; else cc_run() { in_env "$@"; }; fi
if cc_run bash -c "\${CC:-gcc} -O2 -Wall -o '$selftest' '$HERE/sdrplay_selftest.c' \
        -I/usr/local/include -L/usr/local/lib -lsdrplay_api \
        -Wl,-rpath,/usr/local/lib"; then
    pass "self-test compiled"
else
    fail "self-test did not compile"
fi

step "Tests: hardware"
if ! lsusb -d "$RSPDUO_USB" >/dev/null 2>&1; then
    skip "no RSPduo on USB ($RSPDUO_USB); plug it in and run: $0 --test-only"
else
    pass "RSPduo on USB: $(lsusb -d "$RSPDUO_USB")"

    echo "  -- C self-test (single tuner, then dual tuner)"
    set +e
    "$selftest" | sed 's/^/  | /'
    rc=${PIPESTATUS[0]}
    set -e
    case $rc in
        0) pass "C self-test" ;;
        2) fail "C self-test: API sees no RSPduo (USB permissions? replug, or reboot)" ;;
        *) fail "C self-test (exit $rc)" ;;
    esac

    if [ "$SYSTEM_ONLY" -eq 1 ]; then
    skip "conda SoapySDR enumeration and Python capture (--system-only)"
    else
    echo "  -- SoapySDR enumeration"
    found="$(in_env SoapySDRUtil --find="driver=sdrplay" 2>&1 || true)"
    sed 's/^/  | /' <<<"$found"
    if grep -q 'driver = sdrplay' <<<"$found"; then
        pass "SoapySDR finds the RSPduo"
    else
        fail "SoapySDR does not find the RSPduo"
    fi

    echo "  -- Python capture through SoapySDR (tuner 1, 1 s at 2.048 MS/s)"
    set +e
    in_env python - <<'EOF'
import sys, time
import numpy as np
import SoapySDR
from SoapySDR import SOAPY_SDR_RX, SOAPY_SDR_CF32

# Right after another program releases the radio, the API service can
# report no devices for a moment, and Device() then fails with "no match"
# (seen 2026-12-19, straight after the enumeration test). Retry, and say
# how many attempts it took.
dev = None
for attempt in range(1, 11):
    try:
        dev = SoapySDR.Device({"driver": "sdrplay"})
        break
    except RuntimeError as e:
        print(f"  | open attempt {attempt}: {e}")
        time.sleep(1.0)
if dev is None:
    sys.exit("SoapySDR could not open the RSPduo in 10 attempts")
print(f"  | opened on attempt {attempt}")
info = dev.getHardwareInfo()
print("  | hardware:", dict(info))
print("  | antennas:", list(dev.listAntennas(SOAPY_SDR_RX, 0)))
print("  | gains:", list(dev.listGains(SOAPY_SDR_RX, 0)))
keys = [a.key for a in dev.getSettingInfo()]
if "biasT_ctrl" in keys:
    dev.writeSetting("biasT_ctrl", "false")
    state = dev.readSetting("biasT_ctrl")
    print("  | biasT_ctrl:", state)
    if state not in ("false", "0"):
        sys.exit("bias-T is not off")
fs = 2.048e6
dev.setSampleRate(SOAPY_SDR_RX, 0, fs)
dev.setFrequency(SOAPY_SDR_RX, 0, 100e6)
st = dev.setupStream(SOAPY_SDR_RX, SOAPY_SDR_CF32, [0])
dev.activateStream(st)
buf = np.empty(65536, np.complex64)
got, drops, t0 = 0, 0, time.monotonic()
while time.monotonic() - t0 < 1.0:
    sr = dev.readStream(st, [buf], len(buf), timeoutUs=500000)
    if sr.ret > 0:
        got += sr.ret
        last = buf[:sr.ret].copy()
    else:
        drops += 1
secs = time.monotonic() - t0
dev.deactivateStream(st)
dev.closeStream(st)
rate = got / secs
rms_db = 10 * np.log10(np.mean(np.abs(last) ** 2) + 1e-20)
print(f"  | {rate:.0f} samples/s, {drops} empty or error reads, rms {rms_db:.1f} dBFS")
if abs(rate - fs) / fs > 0.05:
    sys.exit("sample rate off by more than 5%")
EOF
    rc=$?
    set -e
    if [ $rc -eq 0 ]; then pass "Python capture"; else fail "Python capture (exit $rc)"; fi
    fi
fi

step "Summary"
if [ "$FAILS" -eq 0 ]; then
    echo "  all checks passed"
    if [ "$SYSTEM_ONLY" -eq 1 ]; then
        echo "  next: $HERE/install_sdr_apps_fedora.sh"
    else
        echo "  viewer: conda run -n $ENV_NAME python $HERE/spectrum_viewer/viewer.py"
    fi
else
    echo "  $FAILS check(s) failed"
fi
exit $(( FAILS > 0 ))

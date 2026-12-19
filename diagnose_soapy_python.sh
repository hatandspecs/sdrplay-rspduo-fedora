#!/usr/bin/env bash
# diagnose_soapy_python.sh -- why SoapySDR finds the RSPduo from SoapySDRUtil
# but not from Python in the same conda env (2026-12-19: Device() raised
# "no match" ten times in a row while SoapySDRUtil --find listed the radio).
#
# Each step only lists devices or opens the radio briefly; nothing transmits.
# Run from the repository root:  ./diagnose_soapy_python.sh 2>&1 | tee build/diag.txt
set -u
ENV=sdrplay_rspduo
run() { conda run --no-capture-output -n "$ENV" "$@"; }
hr() { printf '\n== %s\n' "$*"; }

hr "1. SoapySDRUtil --find (expected: 4 devices)"
run SoapySDRUtil --find=driver=sdrplay 2>&1 | grep -E 'Found device|label' | sed 's/[0-9A-F]\{10\}/<serial>/'

hr "2. Python enumerate, string args"
run python -c "import SoapySDR as S; r=S.Device.enumerate('driver=sdrplay'); print(len(r), 'devices')" 2>&1

hr "3. Python enumerate, dict args"
run python -c "import SoapySDR as S; r=S.Device.enumerate({'driver':'sdrplay'}); print(len(r), 'devices')" 2>&1

hr "4. Python enumerate after importing numpy first (the test does this)"
run python -c "import numpy, SoapySDR as S; r=S.Device.enumerate('driver=sdrplay'); print(len(r), 'devices')" 2>&1

hr "5. Python enumerate with SoapySDR debug logging"
SOAPY_SDR_LOG_LEVEL=DEBUG run python -c "import SoapySDR as S; S.setLogLevel(S.SOAPY_SDR_DEBUG); r=S.Device.enumerate('driver=sdrplay'); print(len(r), 'devices')" 2>&1 | sed 's/[0-9A-F]\{10\}/<serial>/' | tail -20

hr "6. Python open, single-tuner mode named explicitly"
run python -c "import SoapySDR as S; d=S.Device('driver=sdrplay,mode=ST'); print('opened:', d.getHardwareKey())" 2>&1 | tail -3

hr "7. SoapySDRUtil --probe (opens the radio from C++)"
run SoapySDRUtil --probe=driver=sdrplay 2>&1 | grep -iE 'driver|hardware|error|antenna|channels' | head -8

hr "8. API service log since boot (last 15 lines)"
journalctl -u sdrplay -b --no-pager 2>&1 | tail -15 | sed 's/[0-9A-F]\{10\}/<serial>/'

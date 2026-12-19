#!/usr/bin/env bash
# sdrpp_enable_soapy.sh -- give Fedora's SDR++ a SoapySDR source.
#
# Fedora's sdrpp package ships the SoapySDR plugin (soapy_source.so), but the
# default config SDR++ writes on first start never creates an instance of it,
# so "SoapySDR" is missing from the Source list and the RSPduo cannot be
# selected. The same default config lists sources whose plugins Fedora does
# not ship (including "SDRplay Source"); those fail to load and are harmless.
# Found 2026-12-19 with sdrpp 1.2.1-9.fc45.
#
# This adds  "SoapySDR Source": {"enabled": true, "module": "soapy_source"}
# to ~/.config/sdrpp/config.json, after a timestamped backup. SDR++ must be
# closed: it rewrites the file while it runs.
#
# Usage:  ./sdrpp_enable_soapy.sh
set -euo pipefail
CFG="${XDG_CONFIG_HOME:-$HOME/.config}/sdrpp/config.json"

if pgrep -x sdrpp >/dev/null; then
    echo "SDR++ is running; close it first (it rewrites $CFG on exit)" >&2
    exit 1
fi
if [ ! -f "$CFG" ]; then
    echo "no $CFG yet: start sdrpp once, close it, then rerun this" >&2
    exit 1
fi

/usr/bin/python3 - "$CFG" <<'EOF'
import json, shutil, sys, time
path = sys.argv[1]
with open(path) as f:
    cfg = json.load(f)
inst = cfg.setdefault("moduleInstances", {})
if any(v.get("module") == "soapy_source" for v in inst.values()):
    print(f"  SoapySDR source already configured in {path}")
    sys.exit(0)
backup = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
shutil.copy2(path, backup)
inst["SoapySDR Source"] = {"enabled": True, "module": "soapy_source"}
with open(path, "w") as f:
    json.dump(cfg, f, indent=4)
print(f"  added 'SoapySDR Source' to {path} (backup: {backup})")
EOF

"""Point SoapySDR at the conda env this interpreter belongs to.

The conda-forge SoapySDR build looks for driver modules under
$CONDA_PREFIX, not under its own install prefix, and ignores
SOAPY_SDR_ROOT. Running the env's python by path from another active env
(such as base) leaves CONDA_PREFIX on that other env, SoapySDR loads no
sdrplay module, and every open fails with "SoapySDR::Device::make() no
match". Import this module before SoapySDR.
"""
import os
import sys

os.environ["CONDA_PREFIX"] = sys.prefix

# The sdrplay driver logs the radio's serial number at INFO level each time
# it opens or swaps tuners. Keep warnings and errors, drop the rest, so the
# serial never lands in a terminal capture that gets pasted somewhere.
import SoapySDR  # noqa: E402

SoapySDR.setLogLevel(SoapySDR.SOAPY_SDR_WARNING)

# The driver also writes a bare "O" to the terminal for every buffer overflow
# (samples dropped because the program did not read in time), at the SSI
# level, which the log level above does not filter. Count those instead of
# printing them; pass warnings and errors through; drop everything else,
# which also keeps the INFO lines with the serial out for good.
_overflows = 0


def _log(level, message):
    global _overflows
    if level == SoapySDR.SOAPY_SDR_SSI:
        _overflows += message.count("O")
        return
    if level <= SoapySDR.SOAPY_SDR_WARNING:
        name = {1: "FATAL", 2: "CRITICAL", 3: "ERROR", 4: "WARNING"}.get(level, level)
        print(f"[{name}] {message}", file=sys.stderr, flush=True)


SoapySDR.registerLogHandler(_log)


def overflows():
    """Buffer overflows the driver has reported since startup."""
    return _overflows

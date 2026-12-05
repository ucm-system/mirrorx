"""NIC-style network throughput sampling via Linux /proc/net/dev.

Aggregates receive/transmit byte counters across all non-loopback
interfaces of the container's network namespace and computes a sliding
rate over successive samples — the same way system monitors report
interface speed. This is REAL byte throughput, not an estimate.

Rates are deployment-wide: concurrent syncs share one network namespace,
so per-task attribution is not possible here (the per-task hover-card
rate stays a layer-based estimate).

Windows (local dev) has no /proc, so sampling fails gracefully and the
UI simply hides the rate.
"""

import threading
import time

_lock = threading.Lock()

# Last sample + computed rates; None until the first successful read.
_last: dict = {"ts": None, "rx": None, "tx": None, "rx_bps": None, "tx_bps": None}


def _parse_proc_net_dev(text: str) -> tuple[int, int]:
    """Sum receive/transmit bytes over all non-loopback interfaces.

    /proc/net/dev layout: two header lines, then
    ``iface: rx_bytes rx_packets ... tx_bytes tx_packets ...``
    (receive bytes = field 0, transmit bytes = field 8).
    """
    rx = tx = 0
    for line in text.splitlines()[2:]:
        if ":" not in line:
            continue
        iface, rest = line.split(":", 1)
        if iface.strip() == "lo":
            continue
        fields = rest.split()
        if len(fields) < 9:
            continue
        rx += int(fields[0])
        tx += int(fields[8])
    return rx, tx


def _read_proc_net_dev() -> tuple[int, int]:
    with open("/proc/net/dev", encoding="ascii") as f:
        return _parse_proc_net_dev(f.read())


def sample_network_rate() -> tuple[int | None, int | None]:
    """Return ``(rx_bps, tx_bps)`` since the previous call.

    Called from the stats endpoint, which is polled every ~10s while tasks
    are active — successive samples therefore form a natural sliding window.
    Returns ``(None, None)`` when /proc/net/dev is unavailable (non-Linux).
    Counter resets (container restart) are clamped to zero.
    """
    now = time.monotonic()
    try:
        rx, tx = _read_proc_net_dev()
    except Exception:
        return _last["rx_bps"], _last["tx_bps"]

    with _lock:
        last_ts = _last["ts"]
        if last_ts is None or _last["rx"] is None:
            _last.update(ts=now, rx=rx, tx=tx)
            return _last["rx_bps"], _last["tx_bps"]

        dt = now - last_ts
        if dt < 1:
            return _last["rx_bps"], _last["tx_bps"]

        rx_bps = max(0, int((rx - _last["rx"]) / dt))
        tx_bps = max(0, int((tx - _last["tx"]) / dt))
        _last.update(ts=now, rx=rx, tx=tx, rx_bps=rx_bps, tx_bps=tx_bps)
        return rx_bps, tx_bps

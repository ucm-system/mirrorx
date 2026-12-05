"""Tests for NIC-style network throughput sampling."""

import time
from unittest.mock import patch

from app import netstats


class TestParseProcNetDev:
    def test_sums_non_loopback_interfaces(self):
        text = (
            "Inter-|   Receive                            |  Transmit\n"
            " face |bytes    packets errs drop fifo frame|bytes    packets errs drop fifo colls carrier\n"
            "    lo: 12345678    98765    0    0    0     0  12345678    98765    0    0    0     0       0          0\n"
            "  eth0: 500000000  123456    0    0    0     0          0          0  400000000  100000    0    0    0     0       0          0\n"
            "  eth1: 100000000   23456    0    0    0     0          0          0   50000000   20000    0    0    0     0       0          0\n"
        )
        rx, tx = netstats._parse_proc_net_dev(text)
        assert rx == 600_000_000  # lo excluded
        assert tx == 450_000_000

    def test_malformed_lines_are_skipped(self):
        text = "garbage\nno-colon line\n  eth0: 100 5 0 0 0 0 0 0 50 4 0 0 0 0 0 0\n"
        rx, tx = netstats._parse_proc_net_dev(text)
        assert (rx, tx) == (100, 50)


class TestSampleNetworkRate:
    def setup_method(self):
        netstats._last.update(ts=None, rx=None, tx=None, rx_bps=None, tx_bps=None)

    def teardown_method(self):
        netstats._last.update(ts=None, rx=None, tx=None, rx_bps=None, tx_bps=None)

    def test_first_sample_returns_none_rates(self):
        with patch.object(netstats, "_read_proc_net_dev", return_value=(1000, 800)):
            rx, tx = netstats.sample_network_rate()
        assert (rx, tx) == (None, None)

    def test_second_sample_computes_rate(self):
        real_time = {"t": 100.0}
        with patch.object(netstats, "_read_proc_net_dev", return_value=(1000, 800)), \
             patch.object(netstats.time, "monotonic", side_effect=lambda: real_time["t"]):
            netstats.sample_network_rate()

            real_time["t"] = 110.0  # 10s later
            with patch.object(netstats, "_read_proc_net_dev", return_value=(6000, 4800)):
                rx, tx = netstats.sample_network_rate()

        assert rx == 500  # (6000-1000)/10
        assert tx == 400

    def test_counter_reset_clamps_to_zero(self):
        real_time = {"t": 100.0}
        with patch.object(netstats, "_read_proc_net_dev", return_value=(1000, 800)), \
             patch.object(netstats.time, "monotonic", side_effect=lambda: real_time["t"]):
            netstats.sample_network_rate()

            real_time["t"] = 110.0
            with patch.object(netstats, "_read_proc_net_dev", return_value=(10, 5)):  # reset
                rx, tx = netstats.sample_network_rate()

        assert (rx, tx) == (0, 0)

    def test_unavailable_proc_returns_none(self):
        with patch.object(netstats, "_read_proc_net_dev", side_effect=OSError("/proc missing")):
            rx, tx = netstats.sample_network_rate()
        assert (rx, tx) == (None, None)

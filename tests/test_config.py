"""No-network tests for bind-address resolution.

`serve --iface` replaced `--host 0.0.0.0` on 2026-11-18. The exposure it
fixed: quasimodo sits on two networks, so `0.0.0.0` served this
unauthenticated UI to the household wifi as well as the fleet LAN. Binding a
literal address instead would break the fleet rule against hardcoding a LAN
IP, so an interface name is the only identifier that is both specific and
stable.
"""
from __future__ import annotations

import os
import tempfile
import unittest

os.environ.setdefault("PORTRENDER_DATA", tempfile.mkdtemp(prefix="portrender-test-"))
os.environ["PORTRENDER_QUIET"] = "1"

from portrender import config


class TestIfaceBinding(unittest.TestCase):
    def test_loopback_interface_resolves(self):
        self.assertEqual(config.iface_ipv4("lo"), "127.0.0.1")

    def test_absent_interface_raises_rather_than_guessing(self):
        """Must raise, not return a default -- the CLI fails closed on OSError."""
        with self.assertRaises(OSError):
            config.iface_ipv4("portrender-no-such-nic")

    def test_long_interface_name_does_not_overflow_the_ioctl_buffer(self):
        with self.assertRaises(OSError):
            config.iface_ipv4("x" * 64)

    def test_default_host_is_loopback(self):
        """If this ever defaults wide again, the regression is the whole point."""
        self.assertEqual(config.DEFAULT_HOST, "127.0.0.1")


if __name__ == "__main__":
    unittest.main()

"""Where a bot may connect when the address came from someone else: a link in
a profile, a page's links, a redirect. Only to addresses of the public
internet: loopback, private networks and link-local ones, a cloud's
169.254.169.254 among them, are refused. An address is judged by its range
alone: the server's own public address, and a neighbour's, are public here —
what listens on them is the firewall's to close. What the owner may point
inside (`trusts`) and the HTTP library stay with each bot."""

from __future__ import annotations

import errno
import ipaddress

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Globally routable, not reserved, not multicast; an IPv4 address
    wrapped into IPv6 (::ffff:…, 6to4, Teredo, NAT64) is judged by itself."""
    if ip.version == 6:
        if ip in _NAT64:
            return is_public_ip(ipaddress.IPv4Address(int(ip) & 0xFFFF_FFFF))
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if inner is not None:
            return is_public_ip(inner)
        if ip.is_site_local:     # fec0::/10: retired, private, and yet is_global
            return False
    return ip.is_global and not ip.is_reserved and not ip.is_multicast


def is_public(address: str) -> bool:
    """is_public_ip of an address as text; what does not read as an address
    is not a public one."""
    try:
        return is_public_ip(ipaddress.ip_address(address))
    except ValueError:
        return False


class PrivateAddressError(OSError):
    def __init__(self, host: str, text: str = "not a public address"):
        super().__init__(errno.EACCES, text)
        self.host = host


def refused_private(exc: BaseException) -> bool:
    """The connection was refused by PublicOnly, not by the network."""
    return isinstance(exc, PrivateAddressError) or isinstance(getattr(exc, "os_error", None), PrivateAddressError)


class PublicOnly:
    """Mixed into aiohttp's connector, before it in the bases:

        class GuardedConnector(PublicOnly, aiohttp.TCPConnector): ...

    It judges the very addresses the connection is about to use, so a name
    that answers differently a moment after a check gets nowhere; of a mixed
    answer only the public addresses are left. The hook is aiohttp's internal
    `_resolve_host`, called for IP literals and names alike: each bot pins
    aiohttp and has a test that fails when an upgrade stops calling it.

    Not for a session with a proxy (`proxy=`, `trust_env=True`): there the
    connection goes to the proxy, and the address behind it is never seen."""

    refusal = "not a public address"     # the error's text, in the bot's language

    def trusts(self, host: str, port: int) -> bool:
        """An address the owner chose, which may point inside. None by default."""
        return False

    async def _resolve_host(self, host, port, traces=None):
        infos = await super()._resolve_host(host, port, traces)
        if self.trusts(host, port):
            return infos
        public = [info for info in infos if is_public(info["host"])]
        if not public:
            raise PrivateAddressError(host, self.refusal)
        return public

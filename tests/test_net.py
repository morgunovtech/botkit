"""Where a bot may connect: the judgement of an address and the connector's hook."""

import asyncio

import pytest

from botkit.net import PrivateAddressError, PublicOnly, is_public, refused_private


def test_public_and_internal_addresses():
    public = ["93.184.215.14", "1.1.1.1", "2606:4700::1111", "::ffff:93.184.215.14", "64:ff9b::5db8:d70e"]
    internal = ["127.0.0.1", "0.0.0.0", "10.0.0.5", "172.17.0.1", "192.168.1.1", "169.254.169.254",
                "100.100.100.200", "224.0.0.1", "239.255.255.250", "240.0.0.1", "::1", "::", "fd00:ec2::254",
                "fe80::1", "fe80::1%eth0", "fec0::2", "ff02::1", "::ffff:127.0.0.1", "::ffff:10.0.0.5", "::127.0.0.1",
                "64:ff9b::7f00:1", "64:ff9b::a9fe:a9fe",                      # NAT64: 127.0.0.1, 169.254.169.254
                "2002:7f00:1::1", "2001:0:4136:e378:8000:63bf:80ff:fffe",     # 6to4 and Teredo around 127.0.0.1
                "", "example.com", "0x7f.1"]                                  # not addresses
    assert [a for a in public if not is_public(a)] == []
    assert [a for a in internal if is_public(a)] == []


class Resolver:
    """Stands in for aiohttp's connector: a name resolves to what it lists."""

    async def _resolve_host(self, host, port, traces=None):
        return [{"host": a, "port": port} for a in host.split(",")]


class Guarded(PublicOnly, Resolver):
    refusal = "own words"


class Trusting(Guarded):
    def trusts(self, host, port):
        return port == 8080


def ask(connector, host, port=80):
    return [i["host"] for i in asyncio.run(connector._resolve_host(host, port))]


def test_only_public_addresses_are_left():
    assert ask(Guarded(), "1.1.1.1") == ["1.1.1.1"]
    assert ask(Guarded(), "10.0.0.5,1.1.1.1,::1") == ["1.1.1.1"]


def test_an_internal_address_is_refused_unless_trusted():
    with pytest.raises(PrivateAddressError) as refused:
        ask(Trusting(), "127.0.0.1")
    assert refused.value.host == "127.0.0.1" and "own words" in str(refused.value)
    assert ask(Trusting(), "127.0.0.1", 8080) == ["127.0.0.1"]


def test_the_refusal_is_told_from_a_network_error():
    wrapped = OSError("cannot connect")
    wrapped.os_error = PrivateAddressError("nas")            # how aiohttp's ClientConnectorError carries it
    assert refused_private(PrivateAddressError("nas")) and refused_private(wrapped)
    assert not refused_private(OSError("refused")) and not refused_private(TimeoutError())

"""Basic unit tests for get_ip_family() and IPv6 suffix masks."""
# pylint: disable=import-error

import unittest
import unittest.mock

from foomuuri import get_ip_family, single_or_set


class TestIsIpAddress(unittest.TestCase):
    """Basic unit tests for get_ip_family()."""

    def test_ipv4_address(self):
        """Test for IPv4 address."""
        self.assertEqual(get_ip_family(''), 0)
        self.assertEqual(get_ip_family('[127.0.0.1]'), 0)

        self.assertEqual(get_ip_family('127.0.0.1'), 4)
        self.assertEqual(get_ip_family('-127.0.0.1'), 4)

    def test_ipv4_network(self):
        """Test for IPv4 network."""
        self.assertEqual(get_ip_family(''), 0)
        self.assertEqual(get_ip_family('127.0.0.0/-16'), 0)

        self.assertEqual(get_ip_family('127.0.0.0/8'), 4)
        self.assertEqual(get_ip_family('127.0.0.1/8'), 4)
        self.assertEqual(get_ip_family('-127.0.0.0/8'), 4)

    def test_ipv4_range(self):
        """Test for IPv4 range."""
        self.assertEqual(get_ip_family('-'), 0)
        self.assertEqual(get_ip_family('127.0.0.0/8-127.0.0.0/8'), 0)
        self.assertEqual(get_ip_family('127.0.0.2-127.0.0.1'), 0)

        self.assertEqual(get_ip_family('127.0.0.1-127.0.0.1'), 4)
        self.assertEqual(get_ip_family('127.0.0.1-127.0.0.2'), 4)

    def test_ipv6_address(self):
        """Test for IPv6 address."""
        self.assertEqual(get_ip_family(''), 0)

        self.assertEqual(get_ip_family('::'), 6)
        self.assertEqual(get_ip_family('[::]'), 6)
        self.assertEqual(get_ip_family('-::'), 6)

    def test_ipv6_network(self):
        """Test for IPv6 network."""
        self.assertEqual(get_ip_family(''), 0)
        self.assertEqual(get_ip_family('::/129'), 0)
        self.assertEqual(get_ip_family('[::]/-64'), 0)

        self.assertEqual(get_ip_family('::/64'), 6)
        self.assertEqual(get_ip_family('::1/64'), 6)
        self.assertEqual(get_ip_family('::/-64'), 6)
        self.assertEqual(get_ip_family('[::]/64'), 6)
        self.assertEqual(get_ip_family('-::/64'), 6)

    def test_ipv6_range(self):
        """Test for IPv6 range."""
        self.assertEqual(get_ip_family('-'), 0)
        self.assertEqual(get_ip_family('1::/64-1::/64'), 0)
        self.assertEqual(get_ip_family('::-::/-64'), 0)
        self.assertEqual(get_ip_family('::2-::1'), 0)

        self.assertEqual(get_ip_family('::-::'), 6)
        self.assertEqual(get_ip_family('::1-::2'), 6)

    def test_strict(self):
        """Test address detection for strict=True."""
        self.assertEqual(get_ip_family('-127.0.0.1', strict=True), 0)
        self.assertEqual(get_ip_family('-127.0.0.0/24', strict=True), 0)
        self.assertEqual(get_ip_family('-::', strict=True), 0)
        self.assertEqual(get_ip_family('-::/64', strict=True), 0)
        self.assertEqual(get_ip_family('::/-64', strict=True), 0)
        self.assertEqual(get_ip_family('::%interface', strict=True), 0)

        self.assertEqual(get_ip_family('127.0.0.1', strict=True), 4)
        self.assertEqual(get_ip_family('127.0.0.0/24', strict=True), 4)
        self.assertEqual(get_ip_family('127.0.0.1/8', strict=True), 4)
        self.assertEqual(get_ip_family('127.0.0.1-127.0.0.2', strict=True), 4)
        self.assertEqual(get_ip_family('::', strict=True), 6)
        self.assertEqual(get_ip_family('[::]', strict=True), 6)
        self.assertEqual(get_ip_family('::/64', strict=True), 6)
        self.assertEqual(get_ip_family('::1/64', strict=True), 6)
        self.assertEqual(get_ip_family('[::/64]', strict=True), 6)
        self.assertEqual(get_ip_family('[::]/64', strict=True), 6)
        self.assertEqual(get_ip_family('::1-::2', strict=True), 6)


class TestSuffixMask(unittest.TestCase):
    """Unit tests for IPv6 suffix masks in single_or_set()."""

    def test_single_suffix_masks(self):
        """Test single IPv6 suffix masks across the full 0..128 range."""
        self.assertEqual(single_or_set('::/-0'), '& :: == ::')
        self.assertEqual(
            single_or_set('::10:0:0:f00/-64'),
            '& ::ffff:ffff:ffff:ffff == ::10:0:0:f00',
        )
        self.assertEqual(
            single_or_set('-::10:0:0:f00/-64'),
            '& ::ffff:ffff:ffff:ffff != ::10:0:0:f00',
        )
        self.assertEqual(
            single_or_set('::1/-112'),
            '& 0:ffff:ffff:ffff:ffff:ffff:ffff:ffff == ::1',
        )
        self.assertEqual(
            single_or_set('::1/-113'),
            '& 1:ffff:ffff:ffff:ffff:ffff:ffff:ffff == ::1',
        )
        self.assertEqual(
            single_or_set('::1/-128'),
            '& ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff == ::1',
        )

    def test_multiple_suffix_masks(self):
        """Test multiple IPv6 suffix masks with the same mask."""
        self.assertEqual(
            single_or_set(['::2/-64', '::1/-64']),
            '& ::ffff:ffff:ffff:ffff == { ::1, ::2 }',
        )
        self.assertEqual(
            single_or_set(['-::2/-64', '-::1/-64']),
            '& ::ffff:ffff:ffff:ffff != { ::1, ::2 }',
        )
        self.assertEqual(
            single_or_set(['::1/-64', '::1/-64']),
            '& ::ffff:ffff:ffff:ffff == ::1',
        )

    def test_iplist_name_with_slash_dash(self):
        """Test @iplist name containing '/-' is not treated as suffix mask."""
        self.assertEqual(single_or_set(['@_./-_4']), '@_./-_4')

    @unittest.mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_invalid_mixed_suffix_masks(self, fail):
        """Reject mixing different suffix masks or non-suffix addresses."""
        with self.assertRaises(SystemExit):
            single_or_set(['::1/-64', '::2/-32'], 'File line: ')
        fail.assert_called_once_with(
            "File line: Can't mix different suffix masks: ::1/-64 ::2/-32"
        )

        fail.reset_mock()
        with self.assertRaises(SystemExit):
            single_or_set(['::1/-64', '2001:db8::1'], 'File line: ')
        fail.assert_called_once_with(
            "File line: Can't mix suffix mask and non-suffix mask "
            'addresses: ::1/-64 2001:db8::1'
        )


class TestSingleOrSetQuoting(unittest.TestCase):
    """Unit tests for quoting modes in single_or_set()."""

    def test_quote_always_quotes_numeric_and_wildcard_interfaces(self):
        """Interface quoting quotes numeric, dotted, wildcard, dash names."""
        self.assertEqual(single_or_set('100', quote='always'), '"100"')
        self.assertEqual(single_or_set('0.100', quote='always'), '"0.100"')
        self.assertEqual(single_or_set('100*', quote='always'), '"100*"')
        self.assertEqual(single_or_set('100-200', quote='always'), '"100-200"')
        self.assertEqual(single_or_set('-100', quote='always'), '!= "100"')
        self.assertEqual(
            single_or_set('100 0.100 100*', quote='always'),
            '{ "0.100", "100", "100*" }',
        )

    def test_quote_non_numeric_preserves_ids_and_ranges(self):
        """uid/gid quoting keeps ASCII numeric IDs/ranges unquoted."""
        self.assertEqual(single_or_set('123', quote='non_numeric'), '123')
        self.assertEqual(
            single_or_set('100-200', quote='non_numeric'), '100-200'
        )
        self.assertEqual(
            single_or_set('-1000', quote='non_numeric'), '!= 1000'
        )
        self.assertEqual(
            single_or_set('100-200 root _0 300', quote='non_numeric'),
            '{ "_0", "root", 100-200, 300 }',
        )

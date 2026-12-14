"""Unit tests for async PolicyKit authorization in D-Bus handlers."""
# pylint: disable=import-error

import unittest
from unittest import mock

import foomuuri


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class TestDbusAsyncPolkit(unittest.TestCase):
    """Test non-blocking PolicyKit authorization in D-Bus handlers."""

    @staticmethod
    def _make_service(service_cls, zones=None, polkit=None):
        """Instantiate D-Bus service object without connecting to SystemBus."""
        svc = object.__new__(service_cls)
        svc.zones = zones or {'localhost': [], 'public': [], 'internal': []}
        svc.polkit = polkit
        return svc

    def test_concurrent_polkit_calls_do_not_block_each_other(self):
        """A pending interactive Polkit prompt does not block a second call."""
        pending = []

        def fake_check_auth(*_args, **kwargs):
            pending.append(kwargs)

        polkit = mock.MagicMock()
        polkit.CheckAuthorization.side_effect = fake_check_auth
        svc = self._make_service(foomuuri.DbusFirewalld, polkit=polkit)

        reply1, err1 = mock.MagicMock(), mock.MagicMock()
        reply2, err2 = mock.MagicMock(), mock.MagicMock()

        # First call (e.g. unprivileged user waiting on Polkit prompt)
        svc.getZones(':1.100', reply1, err1)
        # Second call (e.g. NetworkManager) arrives before first resolves
        svc.getZones(':1.200', reply2, err2)

        self.assertEqual(len(pending), 2)
        reply1.assert_not_called()
        reply2.assert_not_called()

        # Second call authorizes immediately while first is still pending
        pending[1]['reply_handler']((True, False, {}))
        reply2.assert_called_once_with(['public', 'internal'])
        err2.assert_not_called()
        reply1.assert_not_called()

        # First call is later denied
        pending[0]['reply_handler']((False, False, {}))
        reply1.assert_not_called()
        err1.assert_called_once()
        self.assertIsInstance(
            err1.call_args.args[0], foomuuri.FoomuuriDbusException
        )

    def test_polkit_error_resets_proxy_and_calls_error_cb(self):
        """Polkit D-Bus error warns, clears cached proxy, invokes error_cb."""
        polkit = mock.MagicMock()
        svc = self._make_service(foomuuri.DbusFoomuuri, polkit=polkit)
        reply_cb, error_cb = mock.MagicMock(), mock.MagicMock()

        svc.getZones(':1.10', reply_cb, error_cb)
        error_handler = polkit.CheckAuthorization.call_args.kwargs[
            'error_handler'
        ]

        with mock.patch('foomuuri.warning') as mock_warn:
            error_handler(RuntimeError('polkit timeout'))

        self.assertIsNone(svc.polkit)
        mock_warn.assert_called_once_with('polkit timeout')
        reply_cb.assert_not_called()
        error_cb.assert_called_once()
        self.assertIsInstance(
            error_cb.call_args.args[0], foomuuri.FoomuuriDbusException
        )

    def test_add_interface_authorized_and_action_exception(self):
        """Authorized call returns result; action errors go to error_cb."""
        polkit = mock.MagicMock()
        polkit.CheckAuthorization.side_effect = lambda *_a, **kw: kw[
            'reply_handler'
        ]((True, False, {}))
        svc = self._make_service(foomuuri.DbusFirewalld, polkit=polkit)

        # Valid addInterface
        reply_cb, error_cb = mock.MagicMock(), mock.MagicMock()
        with (
            mock.patch('foomuuri.verbose'),
            mock.patch.object(
                svc,
                'change_interface_zone',
                return_value=('public', 'internal'),
            ) as mock_change,
        ):
            svc.addInterface('internal', 'eth0', ':1.1', reply_cb, error_cb)
        mock_change.assert_called_once_with('eth0', 'internal')
        reply_cb.assert_called_once_with('internal')
        error_cb.assert_not_called()

        # Invalid interface name raises FoomuuriDbusException -> error_cb
        reply_cb, error_cb = mock.MagicMock(), mock.MagicMock()
        svc.addInterface('internal', 'bad"iface', ':1.1', reply_cb, error_cb)
        reply_cb.assert_not_called()
        error_cb.assert_called_once()
        self.assertIn(
            'Invalid interface name', str(error_cb.call_args.args[0])
        )

    def test_no_polkit_fallback_uid_zero_and_nonzero(self):
        """Without Polkit, UID 0 succeeds and non-zero UID fails."""
        svc = self._make_service(foomuuri.DbusFoomuuri, polkit=None)
        fake_dbus_iface = mock.MagicMock()
        fake_dbus_iface.GetConnectionUnixUser.side_effect = [0, 1000]

        def fake_get_object(name, _path):
            if name == 'org.freedesktop.PolicyKit1':
                raise foomuuri.dbus.DBusException('no polkit')
            return mock.MagicMock()

        fake_bus = mock.MagicMock()
        fake_bus.get_object.side_effect = fake_get_object

        with (
            mock.patch('foomuuri.dbus.SystemBus', return_value=fake_bus),
            mock.patch(
                'foomuuri.dbus.Interface', return_value=fake_dbus_iface
            ),
        ):
            r0, e0 = mock.MagicMock(), mock.MagicMock()
            svc.getZones(':1.root', r0, e0)
            r0.assert_called_once_with(['public', 'internal'])
            e0.assert_not_called()

            r1, e1 = mock.MagicMock(), mock.MagicMock()
            svc.getZones(':1.user', r1, e1)
            r1.assert_not_called()
            e1.assert_called_once()
            self.assertIsInstance(
                e1.call_args.args[0], foomuuri.FoomuuriDbusException
            )

    def test_change_interface_zone_rejects_non_lo_in_localhost(self):
        """Non-lo interfaces cannot be added to localhost; lo stays there."""
        svc = self._make_service(foomuuri.DbusFoomuuri)

        # lo -> localhost is a no-op
        self.assertEqual(
            svc.change_interface_zone('lo', 'localhost'), ('', '')
        )

        # lo -> public is rejected
        with (
            mock.patch('foomuuri.warning') as mock_warn,
            self.assertRaises(foomuuri.FoomuuriDbusException),
        ):
            svc.change_interface_zone('lo', 'public')
        mock_warn.assert_called_once()

        # eth0 -> localhost is rejected without touching nft
        with (
            mock.patch('foomuuri.warning') as mock_warn,
            mock.patch('foomuuri.parse_active_interface_zone') as mock_parse,
            self.assertRaises(foomuuri.FoomuuriDbusException),
        ):
            svc.change_interface_zone('eth0', 'localhost')
        mock_parse.assert_not_called()
        mock_warn.assert_called_once_with(
            'Can\'t add interface "eth0" to zone "localhost"'
        )

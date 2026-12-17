"""Unit tests for DbusFoomuuri and DbusFirewalld methods."""
# pylint: disable=import-error

import copy
import unittest
from unittest import mock

import foomuuri


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class _DbusTestBase(unittest.TestCase):
    """Isolate global CONFIG, INTERNAL, and OUT for D-Bus tests."""

    def setUp(self):
        """Prepare isolated copies of CONFIG, INTERNAL, and OUT."""
        self.cfg = copy.deepcopy(foomuuri.CONFIG)
        self.state = copy.deepcopy(foomuuri.INTERNAL)
        self.state.catch_all_interface_zone = ''
        self.out = []
        self.enterContext(mock.patch('foomuuri.CONFIG', self.cfg))
        self.enterContext(mock.patch('foomuuri.INTERNAL', self.state))
        self.enterContext(mock.patch('foomuuri.OUT', self.out))

    @staticmethod
    def _make_service(service_cls, zones=None, authorize=True):
        """Instantiate D-Bus service with an immediately-replying polkit."""
        polkit = mock.MagicMock()

        def fake_check(*_args, **kwargs):
            kwargs['reply_handler']((authorize, False, {}))

        polkit.CheckAuthorization.side_effect = fake_check
        svc = object.__new__(service_cls)
        svc.zones = (
            zones
            if zones is not None
            else {'localhost': [], 'public': ['eth0'], 'internal': ['eth1']}
        )
        svc.polkit = polkit
        return svc


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class TestDbusNftMutations(_DbusTestBase):
    """Test remove_interface, add_interface, apply_out, change_interface."""

    def test_remove_interface_absent_returns_empty(self):
        """Removing an unassigned interface emits no nft commands."""
        old = foomuuri.DbusFoomuuri.remove_interface(
            {'eth0': 'public'}, 'eth9'
        )
        self.assertEqual(old, '')
        self.assertEqual(self.out, [])

    def test_remove_interface_emits_deletes_including_catchall(self):
        """Removing an assigned interface deletes input/output/forward/all."""
        self.state.catch_all_interface_zone = 'public'
        iface_map = {'eth0': 'public', 'eth1': 'internal'}
        old = foomuuri.DbusFoomuuri.remove_interface(iface_map, 'eth0')
        self.assertEqual(old, 'public')
        p = 'delete element inet foomuuri'
        self.assertEqual(
            self.out,
            [
                f'{p} input_zones {{ "eth0" . ipv4, "eth0" . ipv6 }}',
                f'{p} output_zones {{ "eth0" . ipv4, "eth0" . ipv6 }}',
                (
                    f'{p} forward_zones '
                    '{ "eth0" . "eth0" . ipv4, "eth0" . "eth0" . ipv6 }'
                ),
                (
                    f'{p} forward_zones '
                    '{ "eth1" . "eth0" . ipv4, "eth1" . "eth0" . ipv6 }'
                ),
                (
                    f'{p} forward_zones '
                    '{ "eth0" . "eth1" . ipv4, "eth0" . "eth1" . ipv6 }'
                ),
                (
                    f'{p} forward_catchall_input_zones '
                    '{ "eth0" . ipv4, "eth0" . ipv6 }'
                ),
                (
                    f'{p} forward_catchall_output_zones '
                    '{ "eth0" . ipv4, "eth0" . ipv6 }'
                ),
            ],
        )

    def test_add_interface_emits_adds_including_catchall(self):
        """Adding an interface populates input/output/forward/catchall maps."""
        self.state.catch_all_interface_zone = 'public'
        iface_map = {'eth0': 'public', 'eth1': 'internal'}
        foomuuri.DbusFoomuuri.add_interface(iface_map, 'eth0', 'internal')
        p = 'add element inet foomuuri'
        self.assertEqual(
            self.out,
            [
                (
                    f'{p} input_zones '
                    '{ "eth0" . ipv4 : jump internal-localhost_4, '
                    '"eth0" . ipv6 : jump internal-localhost_6 }'
                ),
                (
                    f'{p} output_zones '
                    '{ "eth0" . ipv4 : jump localhost-internal_4, '
                    '"eth0" . ipv6 : jump localhost-internal_6 }'
                ),
                (
                    f'{p} forward_zones '
                    '{ "eth1" . "eth0" . ipv4 : jump internal-internal_4, '
                    '"eth1" . "eth0" . ipv6 : jump internal-internal_6 }'
                ),
                (
                    f'{p} forward_zones '
                    '{ "eth0" . "eth1" . ipv4 : jump internal-internal_4, '
                    '"eth0" . "eth1" . ipv6 : jump internal-internal_6 }'
                ),
                (
                    f'{p} forward_zones '
                    '{ "eth0" . "eth0" . ipv4 : jump internal-internal_4, '
                    '"eth0" . "eth0" . ipv6 : jump internal-internal_6 }'
                ),
                (
                    f'{p} forward_catchall_input_zones '
                    '{ "eth0" . ipv4 : jump internal-public_4, '
                    '"eth0" . ipv6 : jump internal-public_6 }'
                ),
                (
                    f'{p} forward_catchall_output_zones '
                    '{ "eth0" . ipv4 : jump public-internal_4, '
                    '"eth0" . ipv6 : jump public-internal_6 }'
                ),
            ],
        )

    def test_apply_out_pipes_formatted_lines_to_nft(self):
        """apply_out() pipes save_final(None) into nft --file -."""
        self.out.extend(['delete element inet foomuuri input_zones { "x" }'])
        with mock.patch('foomuuri.run_program_rc', return_value=0) as run_mock:
            rc = foomuuri.DbusFoomuuri.apply_out()
        self.assertEqual(rc, 0)
        run_mock.assert_called_once_with(
            ['nft', '--file', '-'],
            stdin='delete element inet foomuuri input_zones { "x" }',
        )

    def test_change_interface_zone_move_remove_and_errors(self):
        """Cover move, remove, unknown zone, '*', and nft failure paths."""
        svc = self._make_service(foomuuri.DbusFoomuuri)

        # Move eth0 from public -> internal
        self.out.append('stale-command')
        with (
            mock.patch(
                'foomuuri.parse_active_interface_zone',
                return_value={'eth0': 'public'},
            ),
            mock.patch('foomuuri.run_program_rc', return_value=0) as run_mock,
        ):
            result = svc.change_interface_zone('eth0', 'internal')
        self.assertEqual(result, ('public', 'internal'))
        stdin = run_mock.call_args.kwargs['stdin']
        self.assertNotIn('stale-command', stdin)
        self.assertIn('delete element inet foomuuri input_zones', stdin)
        self.assertIn('add element inet foomuuri input_zones', stdin)

        # Remove eth0 (empty new_zone)
        with (
            mock.patch(
                'foomuuri.parse_active_interface_zone',
                return_value={'eth0': 'public'},
            ),
            mock.patch('foomuuri.run_program_rc', return_value=0) as run_mock,
        ):
            result = svc.change_interface_zone('eth0', '')
        self.assertEqual(result, ('public', ''))
        stdin = run_mock.call_args.kwargs['stdin']
        self.assertIn('delete element inet foomuuri input_zones', stdin)
        self.assertNotIn('add element inet foomuuri input_zones', stdin)

        # Unknown zone
        with (
            mock.patch('foomuuri.warning') as warn_mock,
            self.assertRaisesRegex(
                foomuuri.FoomuuriDbusException, 'Zone "nope" is unknown'
            ),
        ):
            svc.change_interface_zone('eth0', 'nope')
        warn_mock.assert_called_once_with('Zone "nope" is unknown')

        # Catch-all wildcard '*'
        with (
            mock.patch('foomuuri.warning') as warn_mock,
            self.assertRaisesRegex(
                foomuuri.FoomuuriDbusException, 'catch all interface'
            ),
        ):
            svc.change_interface_zone('*', 'public')
        warn_mock.assert_called_once()

        # nft apply failure
        with (
            mock.patch(
                'foomuuri.parse_active_interface_zone', return_value={}
            ),
            mock.patch('foomuuri.run_program_rc', return_value=1),
            self.assertRaisesRegex(
                foomuuri.FoomuuriDbusException, 'Failed to modify interface'
            ),
        ):
            svc.change_interface_zone('eth0', 'public')

    def test_parse_default_zone_precedence(self):
        """Prefer explicit zone, then configured zone{}, then dbus_zone."""
        self.cfg.dbus_zone = 'public'
        svc = self._make_service(foomuuri.DbusFoomuuri)
        self.assertEqual(
            svc.parse_default_zone('eth0', 'internal'), 'internal'
        )
        self.assertEqual(svc.parse_default_zone('eth1', ''), 'internal')
        self.assertEqual(svc.parse_default_zone('eth9', ''), 'public')


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class TestDbusZoneAndSourceMethods(_DbusTestBase):
    """Test async D-Bus methods on DbusFoomuuri and DbusFirewalld."""

    def test_zone_methods_on_foomuuri_and_firewalld(self):
        """Exercise getZones, addInterface, changeZoneOfInterface, remove."""
        for cls in (foomuuri.DbusFoomuuri, foomuuri.DbusFirewalld):
            with self.subTest(cls=cls.__name__):
                svc = self._make_service(cls)

                # getZones omits localhost
                reply, err = mock.MagicMock(), mock.MagicMock()
                svc.getZones(':1.1', reply, err)
                reply.assert_called_once_with(['public', 'internal'])
                err.assert_not_called()

                # addInterface returns new zone
                reply, err = mock.MagicMock(), mock.MagicMock()
                with (
                    mock.patch.object(
                        svc,
                        'change_interface_zone',
                        return_value=('public', 'internal'),
                    ) as chg_mock,
                    mock.patch('foomuuri.verbose'),
                ):
                    svc.addInterface('', 'eth1', ':1.1', reply, err)
                chg_mock.assert_called_once_with('eth1', 'internal')
                reply.assert_called_once_with('internal')
                err.assert_not_called()

                # changeZoneOfInterface returns previous zone
                reply, err = mock.MagicMock(), mock.MagicMock()
                with (
                    mock.patch.object(
                        svc,
                        'change_interface_zone',
                        return_value=('internal', 'public'),
                    ) as chg_mock,
                    mock.patch('foomuuri.verbose'),
                ):
                    svc.changeZoneOfInterface(
                        'public', 'eth1', ':1.1', reply, err
                    )
                chg_mock.assert_called_once_with('eth1', 'public')
                reply.assert_called_once_with('internal')
                err.assert_not_called()

                # removeInterface returns previous zone
                reply, err = mock.MagicMock(), mock.MagicMock()
                with (
                    mock.patch.object(
                        svc,
                        'change_interface_zone',
                        return_value=('public', ''),
                    ) as chg_mock,
                    mock.patch('foomuuri.verbose'),
                ):
                    svc.removeInterface('public', 'eth1', ':1.1', reply, err)
                chg_mock.assert_called_once_with('eth1', '')
                reply.assert_called_once_with('public')
                err.assert_not_called()

                # Invalid interface name rejected via error_cb
                for method_name in (
                    'addInterface',
                    'changeZoneOfInterface',
                    'removeInterface',
                ):
                    reply, err = mock.MagicMock(), mock.MagicMock()
                    getattr(svc, method_name)(
                        'public', 'bad/name', ':1.1', reply, err
                    )
                    reply.assert_not_called()
                    err.assert_called_once()
                    self.assertIsInstance(
                        err.call_args.args[0], foomuuri.FoomuuriDbusException
                    )

    def test_firewalld_source_methods(self):
        """Test getZoneOfSource, changeZoneOfSource, and removeSource."""
        svc = self._make_service(foomuuri.DbusFirewalld)

        # Valid source returns ''
        reply, err = mock.MagicMock(), mock.MagicMock()
        svc.getZoneOfSource('10.0.0.0/24', ':1.2', reply, err)
        reply.assert_called_once_with('')
        err.assert_not_called()

        # Invalid source returns error
        reply, err = mock.MagicMock(), mock.MagicMock()
        svc.getZoneOfSource('not-an-ip', ':1.2', reply, err)
        reply.assert_not_called()
        err.assert_called_once()
        self.assertIn('Invalid source address', str(err.call_args.args[0]))

        # changeZoneOfSource & removeSource return Not implemented
        for method_name, expected in (
            ('changeZoneOfSource', 'Not implemented: change 10.0.0.1 to "z"'),
            ('removeSource', 'Not implemented: remove 10.0.0.1 from "z"'),
        ):
            with self.subTest(method=method_name):
                reply, err = mock.MagicMock(), mock.MagicMock()
                getattr(svc, method_name)('z', '10.0.0.1', ':1.2', reply, err)
                reply.assert_not_called()
                err.assert_called_once()
                self.assertIn(expected, str(err.call_args.args[0]))

    def test_polkit_sync_exception_and_uid_fallback_error(self):
        """Sync CheckAuthorization error resets polkit; bad UID fails."""
        polkit = mock.MagicMock()
        polkit.CheckAuthorization.side_effect = foomuuri.dbus.DBusException(
            'sync boom'
        )
        svc = self._make_service(foomuuri.DbusFoomuuri)
        svc.polkit = polkit

        reply, err = mock.MagicMock(), mock.MagicMock()
        with mock.patch('foomuuri.warning') as warn_mock:
            svc.getZones(':1.3', reply, err)
        warn_mock.assert_called_once_with('sync boom')
        self.assertIsNone(svc.polkit)
        reply.assert_not_called()
        err.assert_called_once()

        # Polkit absent + GetConnectionUnixUser raises DBusException -> denied
        svc.polkit = None
        bus = mock.MagicMock()
        bus.get_object.side_effect = [
            foomuuri.dbus.DBusException('no polkit'),
            mock.MagicMock(),
        ]
        dbus_iface = mock.MagicMock()
        dbus_iface.GetConnectionUnixUser.side_effect = (
            foomuuri.dbus.DBusException('no sender')
        )
        reply, err = mock.MagicMock(), mock.MagicMock()
        with (
            mock.patch('dbus.SystemBus', return_value=bus),
            mock.patch('dbus.Interface', return_value=dbus_iface),
        ):
            svc.getZones(':1.4', reply, err)
        reply.assert_not_called()
        err.assert_called_once()
        self.assertIn('Authorization failed', str(err.call_args.args[0]))

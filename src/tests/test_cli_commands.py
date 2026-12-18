"""Unit tests for CLI commands and command dispatch."""
# pylint: disable=import-error

import copy
import io
import itertools
import pathlib
import shutil
import signal
import tempfile
import unittest
from unittest import mock

import foomuuri


class _CliTestBase(unittest.TestCase):
    """Isolate global CONFIG, INTERNAL, and OUT for CLI command tests."""

    def setUp(self):
        """Prepare isolated temp directories and patched global state."""
        root = pathlib.Path(tempfile.mkdtemp(prefix='foomuuri-cli-'))
        self.addCleanup(shutil.rmtree, root)
        self.work_dir = root

        cfg = copy.deepcopy(foomuuri.CONFIG)
        cfg.state_dir = root
        cfg.run_dir = root
        cfg.share_dir = root
        self.cfg = cfg

        state = copy.deepcopy(foomuuri.INTERNAL)
        state.command = ''
        state.parameters = []
        state.catch_all_interface_zone = ''
        self.state = state

        self.out = []
        for attr, value in (
            ('CONFIG', cfg),
            ('INTERNAL', state),
            ('OUT', self.out),
        ):
            self.enterContext(mock.patch.object(foomuuri, attr, value))


class TestCommandStopAndBlock(_CliTestBase):
    """Test command_stop() and command_block()."""

    def test_command_stop_writes_delete_ruleset_and_applies(self):
        """Stop parses hooks, saves delete table ruleset, and calls apply."""
        config = {'hook': [('f:1: ', ['post_stop', '/bin/stopped'])]}
        with (
            mock.patch('foomuuri.minimal_config', return_value=config),
            mock.patch('foomuuri.apply_final', return_value=0) as apply_mock,
        ):
            ret = foomuuri.command_stop()

        self.assertEqual(ret, 0)
        apply_mock.assert_called_once_with()
        self.assertEqual(self.state.post_stop, ['/bin/stopped'])
        next_file = foomuuri.state_file('next_file')
        self.assertEqual(
            next_file.read_text(encoding='utf-8'),
            'table inet foomuuri\ndelete table inet foomuuri\n',
        )

    def test_command_block_loads_block_ruleset(self):
        """Block invokes nft with share_dir/block.fw and returns its code."""
        with (
            mock.patch('foomuuri.minimal_config') as min_mock,
            mock.patch('foomuuri.run_program_rc', return_value=5) as run_mock,
        ):
            ret = foomuuri.command_block()

        self.assertEqual(ret, 5)
        min_mock.assert_called_once_with()
        run_mock.assert_called_once_with(
            ['nft', '--file', self.work_dir / 'block.fw']
        )


class TestCommandStatus(_CliTestBase):
    """Test parse_active_interface_zone() and command_status()."""

    def test_parse_active_interface_zone_skips_lo_and_handles_empty(self):
        """Extract interface->zone mapping while skipping lo and empty json."""
        with mock.patch('foomuuri.nft_json', return_value=None):
            self.assertEqual(foomuuri.parse_active_interface_zone(), {})

        nft_data = {
            'nftables': [
                {'metainfo': {'version': '1.0'}},
                {
                    'map': {
                        'elem': [
                            [
                                {'concat': ['lo', 'ipv4']},
                                {'accept': None},
                            ],
                            [
                                {'concat': ['lo', 'ipv6']},
                                {'accept': None},
                            ],
                            [
                                {'concat': ['eth0', 'ipv4']},
                                {'jump': {'target': 'public-localhost_4'}},
                            ],
                            [
                                {'concat': ['eth0', 'ipv6']},
                                {'jump': {'target': 'public-localhost_6'}},
                            ],
                            [
                                {'concat': ['eth1', 'ipv4']},
                                {'jump': {'target': 'lan-localhost_4'}},
                            ],
                            [
                                {'concat': ['eth1', 'ipv6']},
                                {'jump': {'target': 'lan-localhost_6'}},
                            ],
                        ]
                    }
                },
            ]
        }
        with mock.patch('foomuuri.nft_json', return_value=nft_data):
            self.assertEqual(
                foomuuri.parse_active_interface_zone(),
                {'eth0': 'public', 'eth1': 'lan'},
            )

        # Legacy non-concatenated keys remain supported during live upgrades
        legacy_data = {
            'nftables': [
                {
                    'map': {
                        'elem': [
                            ['lo', {'accept': None}],
                            ['eth0', {'jump': {'target': 'public-localhost'}}],
                        ]
                    }
                }
            ]
        }
        with mock.patch('foomuuri.nft_json', return_value=legacy_data):
            self.assertEqual(
                foomuuri.parse_active_interface_zone(),
                {'eth0': 'public'},
            )

    @mock.patch('foomuuri.fail')
    def test_status_when_not_running_fails(self, fail_mock):
        """Missing foomuuri table calls fail() and returns 1."""
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_zones', return_value={'localhost': []}
            ),
            mock.patch('foomuuri.nft_json', return_value={'nftables': []}),
        ):
            ret = foomuuri.command_status()

        self.assertEqual(ret, 1)
        fail_mock.assert_called_once_with('Foomuuri is not running')

    def test_status_running_daemons_firewalld_and_zones(self):
        """Print running daemons, firewalld warning, and zone table."""
        (self.work_dir / 'foomuuri-dbus.pid').write_text(
            '4321\n', encoding='utf-8'
        )
        (self.work_dir / 'foomuuri-monitor.pid').write_text(
            '9999\n', encoding='utf-8'
        )
        self.state.catch_all_interface_zone = 'public'

        def fake_nft_json(cmd):
            if cmd == 'list tables':
                return {
                    'nftables': [
                        {'table': {'name': 'foomuuri'}},
                        {'table': {'name': 'firewalld'}},
                    ]
                }
            return {
                'nftables': [
                    {
                        'map': {
                            'elem': [
                                [
                                    'eth0',
                                    {'jump': {'target': 'public-localhost'}},
                                ]
                            ]
                        }
                    }
                ]
            }

        def fake_kill(pid, _sig):
            if pid == 9999:
                raise ProcessLookupError

        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_zones',
                return_value={'localhost': [], 'public': ['eth0']},
            ),
            mock.patch('foomuuri.nft_json', side_effect=fake_nft_json),
            mock.patch('os.kill', side_effect=fake_kill),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_status()

        self.assertEqual(ret, 0)
        warn_mock.assert_called_once_with('Firewalld is running')
        output = buf.getvalue()
        self.assertIn('Foomuuri is running', output)
        self.assertIn('Foomuuri-dbus is running, PID 4321', output)
        self.assertIn('Foomuuri-monitor is not running', output)
        self.assertIn('public', output)
        self.assertIn('eth0 *', output)

    def test_status_warns_when_no_interfaces_assigned(self):
        """Print warning line when no interfaces are assigned to any zone."""
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_zones', return_value={'localhost': []}
            ),
            mock.patch(
                'foomuuri.nft_json',
                side_effect=[
                    None,
                    {'nftables': [{'table': {'name': 'foomuuri'}}]},
                ],
            ),
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_status()

        self.assertEqual(ret, 0)
        self.assertIn(
            'Warning: There are no interfaces assigned to any zones',
            buf.getvalue(),
        )


class TestCommandReloadAndTryReload(_CliTestBase):
    """Test command_reload(), input_timeout(), and command_try_reload()."""

    def test_reload_forwards_flags_and_handles_subcommand_errors(self):
        """Reload forwards --flags with timeout=None; only start is fatal."""
        argv = ['foomuuri', '--verbose', '--set=etc_dir=/tmp', 'reload']
        with (
            mock.patch('sys.argv', argv),
            mock.patch('foomuuri.run_program_rc', side_effect=[0, 1]) as run,
        ):
            ret = foomuuri.command_reload()

        self.assertEqual(ret, 0)
        self.assertEqual(
            run.call_args_list,
            [
                mock.call(
                    ['foomuuri', '--verbose', '--set=etc_dir=/tmp', 'start'],
                    timeout=None,
                ),
                mock.call(
                    [
                        'foomuuri',
                        '--verbose',
                        '--set=etc_dir=/tmp',
                        'iplist',
                        'refresh',
                    ],
                    timeout=None,
                ),
            ],
        )

        with (
            mock.patch('sys.argv', argv),
            mock.patch('foomuuri.run_program_rc', return_value=2) as run,
        ):
            ret = foomuuri.command_reload()

        self.assertEqual(ret, 2)
        run.assert_called_once()

    def test_input_timeout_normal_and_interrupted(self):
        """Return answer or '' and always restore prior signal handlers."""
        sigs = (signal.SIGALRM, signal.SIGHUP, signal.SIGINT, signal.SIGTERM)
        prev = [object() for _ in sigs]
        expected_calls = [
            mock.call(sig, foomuuri.alarm_handler) for sig in sigs
        ] + list(itertools.starmap(mock.call, zip(sigs, prev, strict=True)))
        with (
            mock.patch(
                'signal.signal', side_effect=[*prev, *prev]
            ) as sig_mock,
            mock.patch('signal.alarm') as alarm_mock,
            mock.patch('builtins.input', return_value='yes'),
        ):
            self.assertEqual(foomuuri.input_timeout('Prompt? ', 15), 'yes')
        self.assertEqual(
            alarm_mock.call_args_list, [mock.call(15), mock.call(0)]
        )
        self.assertEqual(sig_mock.call_args_list, expected_calls)

        for exc in (KeyboardInterrupt, EOFError):
            with self.subTest(exc=exc):
                buf = io.StringIO()
                with (
                    mock.patch(
                        'signal.signal', side_effect=[*prev, *prev]
                    ) as sig_mock,
                    mock.patch('signal.alarm') as alarm_mock,
                    mock.patch('builtins.input', side_effect=exc),
                    mock.patch('sys.stdout', buf),
                ):
                    self.assertEqual(foomuuri.input_timeout('Prompt? ', 5), '')
                self.assertIn('Timeout', buf.getvalue())
                self.assertEqual(
                    alarm_mock.call_args_list, [mock.call(5), mock.call(0)]
                )
                self.assertEqual(sig_mock.call_args_list, expected_calls)

    def test_try_reload_fails_if_old_ruleset_unreadable(self):
        """Abort try-reload when nft fails to read current ruleset."""
        for old_rules in (None, 'netlink: Error: Operation not permitted\n'):
            with self.subTest(old_rules=old_rules):
                buf = io.StringIO()
                with (
                    mock.patch('foomuuri.minimal_config'),
                    mock.patch(
                        'foomuuri.run_program_pipe', return_value=old_rules
                    ),
                    mock.patch('foomuuri.command_reload') as reload_mock,
                    mock.patch('foomuuri.fail') as fail_mock,
                    mock.patch('sys.stdout', buf),
                ):
                    ret = foomuuri.command_try_reload()
                self.assertEqual(ret, 1)
                fail_mock.assert_called_once_with('Failed to read old ruleset')
                reload_mock.assert_not_called()

    def test_try_reload_returns_reload_error(self):
        """Return command_reload() error without prompting or reverting."""
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch(
                'foomuuri.run_program_pipe',
                return_value='table inet foomuuri {\n}\n',
            ),
            mock.patch('foomuuri.command_reload', return_value=4),
            mock.patch('foomuuri.input_timeout') as prompt_mock,
            mock.patch('foomuuri.apply_final') as apply_mock,
        ):
            ret = foomuuri.command_try_reload()

        self.assertEqual(ret, 4)
        prompt_mock.assert_not_called()
        apply_mock.assert_not_called()

    def test_try_reload_accepted_returns_zero(self):
        """Answering 'yes' keeps new ruleset and returns 0 without revert."""
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch(
                'foomuuri.run_program_pipe',
                return_value='table inet foomuuri {\n}\n',
            ),
            mock.patch('foomuuri.command_reload', return_value=0),
            mock.patch('foomuuri.input_timeout', return_value='Yes'),
            mock.patch('foomuuri.apply_final') as apply_mock,
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_try_reload()

        self.assertEqual(ret, 0)
        apply_mock.assert_not_called()

    def test_try_reload_reverts_to_old_config_on_no_or_timeout(self):
        """Declining or timing out restores old ruleset and returns >= 2."""
        old = 'table inet foomuuri {\n\tchain input {}\n}\n'
        for answer, apply_rc, expected_rc in (('no', 0, 2), ('', 1, 3)):
            with self.subTest(answer=answer, apply_rc=apply_rc):
                buf = io.StringIO()
                cfg = {'hook': [('f:1: ', ['post_start', '/bin/true'])]}
                self.state.post_start = []
                with (
                    mock.patch('foomuuri.minimal_config', return_value=cfg),
                    mock.patch('foomuuri.run_program_pipe', return_value=old),
                    mock.patch('foomuuri.command_reload', return_value=0),
                    mock.patch('foomuuri.input_timeout', return_value=answer),
                    mock.patch('foomuuri.warning') as warn_mock,
                    mock.patch(
                        'foomuuri.apply_final', return_value=apply_rc
                    ) as apply_mock,
                    mock.patch('sys.stdout', buf),
                ):
                    ret = foomuuri.command_try_reload()

                self.assertEqual(ret, expected_rc)
                self.assertEqual(self.state.command, 'start')
                self.assertEqual(self.state.post_start, ['/bin/true'])
                warn_mock.assert_called_once_with('Revert to old config')
                apply_mock.assert_called_once_with()
                saved = foomuuri.state_file('next_file').read_text(
                    encoding='utf-8'
                )
                self.assertIn('delete table inet foomuuri', saved)
                self.assertIn(old, saved)

    def test_try_reload_reverts_to_empty_if_not_previously_running(self):
        """Revert to empty ruleset when Foomuuri was not running before."""
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch(
                'foomuuri.run_program_pipe',
                return_value='Error: No such file or directory\n',
            ),
            mock.patch('foomuuri.command_reload', return_value=0),
            mock.patch('foomuuri.input_timeout', return_value=''),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('foomuuri.apply_final', return_value=0) as apply_mock,
            mock.patch('sys.stdout', buf),
        ):
            ret = foomuuri.command_try_reload()

        self.assertEqual(ret, 2)
        warn_mock.assert_called_once_with(
            'Revert to empty ruleset. Foomuuri was not running.'
        )
        apply_mock.assert_called_once_with()
        saved = foomuuri.state_file('next_file').read_text(encoding='utf-8')
        self.assertEqual(
            saved, 'table inet foomuuri\ndelete table inet foomuuri\n\n\n'
        )


@unittest.skipUnless(foomuuri.HAVE_DBUS, 'python-dbus not installed')
class TestCommandSetWithDbus(_CliTestBase):
    """Test command_set() when python-dbus is installed."""

    def test_invalid_parameters_calls_help(self):
        """Malformed parameters fall back to command_help()."""
        for params in ([], ['interface', 'eth0'], ['zone', 'public']):
            with self.subTest(params=params):
                self.state.parameters = params
                with mock.patch(
                    'foomuuri.command_help', return_value=1
                ) as help_mock:
                    ret = foomuuri.command_set()
                self.assertEqual(ret, 1)
                help_mock.assert_called_once_with()

    def test_change_zone_and_remove_interface(self):
        """Change zone or remove interface via D-Bus object methods."""
        obj = mock.MagicMock()
        bus = mock.MagicMock()
        bus.get_object.return_value = obj

        self.state.parameters = ['interface', 'eth0', 'zone', 'public']
        with mock.patch('dbus.SystemBus', return_value=bus):
            self.assertEqual(foomuuri.command_set(), 0)
        bus.get_object.assert_called_once_with(
            'fi.foobar.Foomuuri1', '/fi/foobar/Foomuuri1'
        )
        obj.changeZoneOfInterface.assert_called_once_with('public', 'eth0')

        for empty_zone in ('-', ''):
            with self.subTest(zone=empty_zone):
                obj.reset_mock()
                self.state.parameters = [
                    'interface',
                    'eth0',
                    'zone',
                    empty_zone,
                ]
                with mock.patch('dbus.SystemBus', return_value=bus):
                    self.assertEqual(foomuuri.command_set(), 0)
                obj.removeInterface.assert_called_once_with('', 'eth0')

    def test_dbus_connect_and_modify_errors_fail(self):
        """DBusException on connect or method call triggers fail()."""
        self.state.parameters = ['interface', 'eth0', 'zone', 'public']
        exc = foomuuri.dbus.exceptions.DBusException('bus down')
        with (
            mock.patch('dbus.SystemBus', side_effect=exc),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_set()
        fail_mock.assert_called_once_with(
            "Can't connect to Foomuuri D-Bus: bus down"
        )

        obj = mock.MagicMock()
        obj.changeZoneOfInterface.side_effect = (
            foomuuri.dbus.exceptions.DBusException('denied')
        )
        bus = mock.MagicMock()
        bus.get_object.return_value = obj
        with (
            mock.patch('dbus.SystemBus', return_value=bus),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_set()
        fail_mock.assert_called_once_with("Can't modify interface: denied")


@unittest.skipIf(foomuuri.HAVE_DBUS, 'python-dbus is installed')
class TestCommandSetWithoutDbus(_CliTestBase):
    """Test command_set() when python-dbus is not installed."""

    @mock.patch('foomuuri.fail')
    def test_command_set_fails_without_dbus(self, fail_mock):
        """Report missing python-dbus when HAVE_DBUS is False."""
        self.assertEqual(foomuuri.command_set(), 0)
        fail_mock.assert_called_once_with('No python-dbus installed')


class TestAlarmHandler(unittest.TestCase):
    """Test alarm_handler() signal callback."""

    def test_alarm_handler_raises_keyboard_interrupt(self):
        """alarm_handler() raises KeyboardInterrupt to abort input()."""
        with self.assertRaises(KeyboardInterrupt):
            foomuuri.alarm_handler(signal.SIGALRM, None)


class TestCommandCounter(_CliTestBase):
    """Test get_counter_values(), command_counter_list(), and reset()."""

    def test_get_counter_values_parses_nft_json_and_handles_none(self):
        """Parse nft counter JSON entries and return None when unavailable."""
        with mock.patch('foomuuri.nft_json', return_value=None):
            self.assertIsNone(foomuuri.get_counter_values())

        nft_data = {
            'nftables': [
                {'metainfo': {'version': '1.1.0'}},
                {'counter': {'name': 'web', 'packets': 12, 'bytes': 3456}},
                {'counter': {'name': 'empty'}},
                {'counter': {}},
            ]
        }
        with mock.patch('foomuuri.nft_json', return_value=nft_data):
            self.assertEqual(
                foomuuri.get_counter_values(),
                {'web': (12, 3456), 'empty': (0, 0)},
            )

    def test_command_counter_list_errors_and_filtering(self):
        """Handle missing/empty counters, full list, and unknown filter."""
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch('foomuuri.get_counter_values', return_value=None),
            mock.patch('foomuuri.fail') as fail_mock,
        ):
            self.assertEqual(foomuuri.command_counter_list(), 1)
        fail_mock.assert_called_once_with(
            "Can't read counter data from kernel"
        )

        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch('foomuuri.get_counter_values', return_value={}),
            mock.patch('foomuuri.fail', side_effect=SystemExit) as fail_mock,
            self.assertRaises(SystemExit),
        ):
            foomuuri.command_counter_list()
        fail_mock.assert_called_once_with(
            'No named counters defined in currently active firewall'
        )

        counters = {'web': (12, 2048), 'dns': (5, 512)}
        self.state.parameters = ['list']
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch('foomuuri.get_counter_values', return_value=counters),
            mock.patch('sys.stdout', buf),
        ):
            self.assertEqual(foomuuri.command_counter_list(), 0)
        out = buf.getvalue()
        self.assertIn('web', out)
        self.assertIn('dns', out)

        self.state.parameters = ['list', 'web', 'missing']
        buf = io.StringIO()
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch('foomuuri.get_counter_values', return_value=counters),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('sys.stdout', buf),
        ):
            self.assertEqual(foomuuri.command_counter_list(), 1)
        warn_mock.assert_called_once_with('Unknown counter: missing')
        self.assertIn('web', buf.getvalue())
        self.assertNotIn('dns', buf.getvalue())

    def test_command_counter_reset_all_filtered_and_unknown(self):
        """Reset all or selected counters and warn on unknown counter names."""
        counters = {'web': (12, 2048), 'dns': (5, 512)}
        self.state.parameters = ['reset']
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch('foomuuri.get_counter_values', return_value=counters),
            mock.patch('foomuuri.nft_command', return_value=0) as nft_mock,
        ):
            self.assertEqual(foomuuri.command_counter_reset(), 0)
        self.assertEqual(
            nft_mock.call_args_list,
            [
                mock.call(
                    'reset counter inet foomuuri web', print_output=False
                ),
                mock.call(
                    'reset counter inet foomuuri dns', print_output=False
                ),
            ],
        )

        self.state.parameters = ['reset', 'web', 'missing']
        with (
            mock.patch('foomuuri.minimal_config'),
            mock.patch('foomuuri.get_counter_values', return_value=counters),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('foomuuri.nft_command', return_value=0) as nft_mock,
        ):
            self.assertEqual(foomuuri.command_counter_reset(), 1)
        warn_mock.assert_called_once_with('Unknown counter: missing')
        nft_mock.assert_called_once_with(
            'reset counter inet foomuuri web', print_output=False
        )


class TestCommandMacroAndRulesetList(_CliTestBase):
    """Test command_macro_list() and command_ruleset_list()."""

    def test_command_macro_list_filters_and_skips_templates(self):
        """Print non-template macros and filter by macro name or value."""
        macros = {
            'http': ['tcp', '80'],
            'web': ['http', 'https'],
            '_template_internal': ['tcp', '1'],
        }
        cases = (
            (['list'], ['tcp 80', 'http https'], ['_template_internal']),
            (
                ['list', 'web'],
                ['http https'],
                ['tcp 80', '_template_internal'],
            ),
            (['list', '80'], ['tcp 80'], ['http https', '_template_internal']),
        )
        for params, expected, unexpected in cases:
            with self.subTest(params=params):
                self.state.parameters = params
                buf = io.StringIO()
                with (
                    mock.patch('foomuuri.read_config', return_value={}),
                    mock.patch(
                        'foomuuri.parse_config_macros', return_value=macros
                    ),
                    mock.patch('sys.stdout', buf),
                ):
                    self.assertEqual(foomuuri.command_macro_list(), 0)
                out = buf.getvalue()
                for item in expected:
                    self.assertIn(item, out)
                for item in unexpected:
                    self.assertNotIn(item, out)

    def test_command_ruleset_list_full_and_zonepairs(self):
        """List full ruleset or selected IPv4/IPv6 zone-zone chains."""
        self.state.parameters = ['list']
        with (
            mock.patch('foomuuri.minimal_config') as min_mock,
            mock.patch('foomuuri.nft_command', return_value=0) as nft_mock,
        ):
            self.assertEqual(foomuuri.command_ruleset_list(), 0)
        min_mock.assert_called_once_with(require_etc_config=False)
        nft_mock.assert_called_once_with('list ruleset')

        self.state.parameters = ['list', 'public-lan', 'bad-zone']
        with (
            mock.patch('foomuuri.minimal_config', return_value={}),
            mock.patch(
                'foomuuri.parse_config_zones',
                return_value={'public': [], 'lan': []},
            ),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('foomuuri.nft_command', return_value=0) as nft_mock,
        ):
            self.assertEqual(foomuuri.command_ruleset_list(), 1)
        warn_mock.assert_called_once_with('Unknown zone-zone: bad-zone')
        self.assertEqual(
            nft_mock.call_args_list,
            [
                mock.call('list chain inet foomuuri public-lan_4'),
                mock.call('list chain inet foomuuri public-lan_6'),
            ],
        )


class TestCommandSubcommandAndLegacyList(_CliTestBase):
    """Test command_subcommand() and legacy command_list()."""

    def test_command_subcommand_defaults_dispatch_and_help_fallback(self):
        """Apply default subcommands, enforce min_args, and fall back."""
        defaults = (
            ('counter', 'command_counter_list', ['list']),
            ('iplist', 'command_iplist_status', ['status']),
            ('macro', 'command_macro_list', ['list']),
            ('ruleset', 'command_ruleset_list', ['list']),
        )
        for cmd, handler_name, expected_params in defaults:
            with self.subTest(cmd=cmd):
                self.state.command = cmd
                self.state.parameters = []
                with mock.patch(
                    f'foomuuri.{handler_name}', return_value=7
                ) as handler_mock:
                    self.assertEqual(foomuuri.command_subcommand(), 7)
                handler_mock.assert_called_once_with()
                self.assertEqual(self.state.parameters, expected_params)

        # Too few args for iplist add -> command_help()
        self.state.command = 'iplist'
        self.state.parameters = ['add', '@ban']
        with mock.patch('foomuuri.command_help', return_value=1) as help_mock:
            self.assertEqual(foomuuri.command_subcommand(), 1)
        help_mock.assert_called_once_with()

        # Enough args for iplist add -> command_iplist_add()
        self.state.parameters = ['add', '@ban', '10.0.0.1']
        with mock.patch(
            'foomuuri.command_iplist_add', return_value=0
        ) as add_mock:
            self.assertEqual(foomuuri.command_subcommand(), 0)
        add_mock.assert_called_once_with()

        # Unknown subcommand -> command_help()
        self.state.command = 'ruleset'
        self.state.parameters = ['unknown']
        with mock.patch('foomuuri.command_help', return_value=1) as help_mock:
            self.assertEqual(foomuuri.command_subcommand(), 1)
        help_mock.assert_called_once_with()

    def test_command_list_legacy_dispatch_and_warnings(self):
        """Warn on obsolete list commands and dispatch to new handlers."""
        cases = (
            ([], 'command_ruleset_list', '"foomuuri ruleset list"', []),
            (
                ['macro', 'http'],
                'command_macro_list',
                '"foomuuri macro list"',
                ['macro', 'http'],
            ),
            (
                ['counter', 'web'],
                'command_counter_list',
                '"foomuuri counter list"',
                ['counter', 'web'],
            ),
            (
                ['public-lan'],
                'command_ruleset_list',
                '"foomuuri ruleset list"',
                ['list', 'public-lan'],
            ),
        )
        for params, target, expected_hint, final_params in cases:
            with self.subTest(params=params):
                self.state.parameters = list(params)
                with (
                    mock.patch('foomuuri.warning') as warn_mock,
                    mock.patch(
                        f'foomuuri.{target}', return_value=0
                    ) as target_mock,
                ):
                    self.assertEqual(foomuuri.command_list(), 0)
                warn_mock.assert_called_once()
                self.assertIn(expected_hint, warn_mock.call_args.args[0])
                target_mock.assert_called_once_with()
                self.assertEqual(self.state.parameters, final_params)


class TestRunCommand(_CliTestBase):
    """Test top-level run_command() dispatch and privilege checks."""

    def test_help_and_version_skip_root_and_syslog(self):
        """Help and version commands run without syslog or root checks."""
        for cmd in ('', 'help'):
            with self.subTest(cmd=cmd):
                self.state.command = cmd
                with (
                    mock.patch(
                        'foomuuri.command_help', return_value=0
                    ) as help_mock,
                    mock.patch('foomuuri.syslog_open_or_close') as syslog_mock,
                ):
                    self.assertEqual(foomuuri.run_command(), 0)
                help_mock.assert_called_once_with(error=False)
                syslog_mock.assert_not_called()

        self.state.command = 'version'
        buf = io.StringIO()
        with (
            mock.patch('sys.stdout', buf),
            mock.patch('foomuuri.syslog_open_or_close') as syslog_mock,
        ):
            self.assertEqual(foomuuri.run_command(), 0)
        self.assertEqual(buf.getvalue().strip(), foomuuri.VERSION)
        syslog_mock.assert_not_called()

    def test_root_warning_unknown_extra_params_and_dispatch(self):
        """Check non-root warning, unknown command, extra args, and return."""
        # Non-root + unknown command
        self.state.command = 'nonexistent'
        with (
            mock.patch('foomuuri.syslog_open_or_close'),
            mock.patch('os.getuid', return_value=1000),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('foomuuri.fail', return_value=1) as fail_mock,
        ):
            self.assertEqual(foomuuri.run_command(), 1)
        self.assertFalse(self.state.root_power)
        warn_mock.assert_called_once_with('Foomuuri should be run as "root"')
        fail_mock.assert_called_once_with('Unknown command: nonexistent')

        # Extra parameters for command that forbids them -> command_help()
        self.state.command = 'start'
        self.state.parameters = ['unexpected']
        with (
            mock.patch('foomuuri.syslog_open_or_close'),
            mock.patch('os.getuid', return_value=0),
            mock.patch('foomuuri.warning') as warn_mock,
            mock.patch('foomuuri.command_help', return_value=1) as help_mock,
        ):
            self.assertEqual(foomuuri.run_command(), 1)
        self.assertTrue(self.state.root_power)
        warn_mock.assert_not_called()
        help_mock.assert_called_once_with()

        # Valid command returning None normalizes to 0
        self.state.command = 'status'
        self.state.parameters = []
        with (
            mock.patch('foomuuri.syslog_open_or_close'),
            mock.patch('os.getuid', return_value=0),
            mock.patch(
                'foomuuri.command_status', return_value=None
            ) as status_mock,
        ):
            self.assertEqual(foomuuri.run_command(), 0)
        status_mock.assert_called_once_with()

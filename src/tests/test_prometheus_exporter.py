"""Unit tests for prometheus-foomuuri-exporter."""
# pylint: disable=import-error

import contextlib
import importlib.abc
import importlib.machinery
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import tempfile
import types
import typing
import unittest
from unittest import mock

HAVE_PROMETHEUS = importlib.util.find_spec('prometheus_client') is not None


def _load_exporter():
    """Load prometheus/prometheus-foomuuri-exporter as a Python module."""
    exporter_path = (
        pathlib.Path(__file__).resolve().parents[2]
        / 'prometheus'
        / 'prometheus-foomuuri-exporter'
    )
    spec = importlib.util.spec_from_loader(
        'prometheus_foomuuri_exporter',
        importlib.machinery.SourceFileLoader(
            'prometheus_foomuuri_exporter',
            str(exporter_path),
        ),
    )
    if (
        spec is None
        or not isinstance(spec.loader, importlib.abc.Loader)
        or (mod := importlib.util.module_from_spec(spec)) is None
    ):
        raise RuntimeError('Failed to load prometheus-foomuuri-exporter')
    spec.loader.exec_module(mod)
    return mod


EXPORTER: typing.Any = _load_exporter() if HAVE_PROMETHEUS else None


@unittest.skipUnless(HAVE_PROMETHEUS, 'prometheus_client not installed')
class TestMonitorCollector(unittest.TestCase):
    """Test MonitorCollector.collect()."""

    def test_valid_monitor_statistics(self):
        """Export up, packet loss ratio, and average ping latency."""
        stats = {
            'isp': {'type': 'group', 'state': True, 'time': []},
            'isp1': {
                'type': 'target',
                'state': True,
                'time': [10.0, None, 20.0, 30.0],
            },
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            stat_file = pathlib.Path(tmpdir) / 'monitor.statistics'
            stat_file.write_text(json.dumps(stats), encoding='utf-8')
            collector = EXPORTER.MonitorCollector(
                types.SimpleNamespace(statistics_file=str(stat_file))
            )
            metrics = {m.name: m.samples for m in collector.collect()}

        up = {
            (s.labels['type'], s.labels['name']): s.value
            for s in metrics['foomuuri_monitor_up']
        }
        self.assertEqual(up, {('group', 'isp'): 1, ('target', 'isp1'): 1})

        loss = {
            (s.labels['type'], s.labels['name']): s.value
            for s in metrics['foomuuri_monitor_packet_loss_ratio']
        }
        self.assertAlmostEqual(loss['target', 'isp1'], 0.25)

        ping = {
            (s.labels['type'], s.labels['name']): s.value
            for s in metrics['foomuuri_monitor_ping_seconds']
        }
        self.assertAlmostEqual(ping['target', 'isp1'], 0.02)

    def test_malformed_or_missing_keys_do_not_crash(self):
        """Malformed entries are skipped and non-numeric pings are excluded."""
        mixed_payload = {
            'broken_entry': 'not-a-dict',
            'missing_type': {'state': True, 'time': [10.0]},
            'missing_state_and_time': {'type': 'target'},
            'bad_time_values': {
                'type': 'target',
                'state': False,
                'time': ['oops', True, 10.0, None],
            },
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            stat_file = pathlib.Path(tmpdir) / 'monitor.statistics'
            collector = EXPORTER.MonitorCollector(
                types.SimpleNamespace(statistics_file=str(stat_file))
            )

            # Non-dict JSON root yields no metrics
            stat_file.write_text('[]', encoding='utf-8')
            self.assertEqual(list(collector.collect()), [])

            # Mixed valid/invalid entries filter out bad entries and bools/strs
            stat_file.write_text(json.dumps(mixed_payload), encoding='utf-8')
            metrics = {m.name: m.samples for m in collector.collect()}

        up = {
            (s.labels['type'], s.labels['name']): s.value
            for s in metrics['foomuuri_monitor_up']
        }
        self.assertEqual(up, {('target', 'bad_time_values'): 0})

        loss = {
            (s.labels['type'], s.labels['name']): s.value
            for s in metrics['foomuuri_monitor_packet_loss_ratio']
        }
        self.assertEqual(list(loss), [('target', 'bad_time_values')])
        self.assertAlmostEqual(loss['target', 'bad_time_values'], 0.25)

        ping = {
            (s.labels['type'], s.labels['name']): s.value
            for s in metrics['foomuuri_monitor_ping_seconds']
        }
        self.assertEqual(list(ping), [('target', 'bad_time_values')])
        self.assertAlmostEqual(ping['target', 'bad_time_values'], 0.01)


@unittest.skipUnless(HAVE_PROMETHEUS, 'prometheus_client not installed')
class TestRulesetCollector(unittest.TestCase):
    """Test RulesetCollector.collect()."""

    @staticmethod
    def _make_collector(set_exclude='^_'):
        """Create RulesetCollector with default filter regexes."""
        return EXPORTER.RulesetCollector(
            EXPORTER.parse_args(['--set-exclude', set_exclude])
        )

    def test_lists_sets_and_counters_separately_with_timeout(self):
        """Uses list sets + list counters, strips only _4/_6, skips ^_."""
        sets_json = json.dumps(
            {
                'nftables': [
                    {'set': {'name': 'foo_4', 'elem': ['10.0.0.1']}},
                    {'set': {'name': 'foo_6', 'elem': ['::1', '::2']}},
                    {'set': {'name': 'customset', 'elem': ['1.2.3.4']}},
                    {'set': {'name': '_lograte_set_4', 'elem': ['10.0.0.1']}},
                    {'set': {'name': '_rate_set_1_4', 'elem': ['10.0.0.2']}},
                ]
            }
        )
        counters_json = json.dumps(
            {
                'nftables': [
                    {
                        'counter': {
                            'name': 'web_in',
                            'bytes': 1234,
                            'packets': 9,
                        }
                    }
                ]
            }
        )
        procs = [
            subprocess.CompletedProcess([], 0, stdout=sets_json),
            subprocess.CompletedProcess([], 0, stdout=counters_json),
        ]
        collector = self._make_collector()
        with mock.patch('subprocess.run', side_effect=procs) as mock_run:
            metrics = {m.name: m.samples for m in collector.collect()}

        self.assertEqual(mock_run.call_count, 2)
        self.assertEqual(
            mock_run.call_args_list[0].args[0],
            ['nft', '--json', 'list', 'sets', 'table', 'inet', 'foomuuri'],
        )
        self.assertEqual(
            mock_run.call_args_list[1].args[0],
            ['nft', '--json', 'list', 'counters', 'table', 'inet', 'foomuuri'],
        )
        for call in mock_run.call_args_list:
            self.assertEqual(call.kwargs['timeout'], 30)

        sets = {
            s.labels['name']: s.value for s in metrics['foomuuri_set_elements']
        }
        self.assertEqual(sets, {'foo': 3, 'customset': 1})

        bytes_total = {
            s.labels['name']: s.value
            for s in metrics['foomuuri_counter_bytes']
            if s.name == 'foomuuri_counter_bytes_total'
        }
        packets_total = {
            s.labels['name']: s.value
            for s in metrics['foomuuri_counter_packets']
            if s.name == 'foomuuri_counter_packets_total'
        }
        self.assertEqual(bytes_total, {'web_in': 1234})
        self.assertEqual(packets_total, {'web_in': 9})

    def test_timeout_or_error_returns_empty(self):
        """TimeoutExpired or non-zero exit returns no metrics cleanly."""
        collector = self._make_collector()
        with mock.patch(
            'subprocess.run',
            side_effect=subprocess.TimeoutExpired('nft', 30),
        ):
            self.assertEqual(list(collector.collect()), [])

        with mock.patch(
            'subprocess.run',
            return_value=subprocess.CompletedProcess([], 1, stdout=''),
        ):
            self.assertEqual(list(collector.collect()), [])


@unittest.skipUnless(HAVE_PROMETHEUS, 'prometheus_client not installed')
class TestParseArgs(unittest.TestCase):
    """Test prometheus-foomuuri-exporter CLI argument validation."""

    def test_defaults_and_both_tls_flags_accepted(self):
        """Default flags compile regexes and paired TLS flags succeed."""
        args = EXPORTER.parse_args([])
        self.assertIsInstance(args.set_include, re.Pattern)
        self.assertIsNone(args.tls_certificate)
        self.assertIsNone(args.tls_key)

        tls_args = EXPORTER.parse_args(
            ['--tls-certificate', 'cert.pem', '--tls-key', 'key.pem']
        )
        self.assertEqual(tls_args.tls_certificate, 'cert.pem')
        self.assertEqual(tls_args.tls_key, 'key.pem')

    def test_single_tls_flag_rejected(self):
        """Passing only --tls-certificate or only --tls-key exits with 2."""
        for argv in (
            ['--tls-certificate', 'cert.pem'],
            ['--tls-key', 'key.pem'],
        ):
            with self.subTest(argv=argv):
                stderr = io.StringIO()
                with (
                    contextlib.redirect_stderr(stderr),
                    self.assertRaises(SystemExit) as ctx,
                ):
                    EXPORTER.parse_args(argv)
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn(
                    '--tls-certificate and --tls-key must be used together',
                    stderr.getvalue(),
                )

    def test_invalid_regex_flag_rejected(self):
        """Invalid regex on any filter flag exits with argparse error."""
        for flag in (
            '--set-include',
            '--set-exclude',
            '--counter-include',
            '--counter-exclude',
        ):
            with self.subTest(flag=flag):
                stderr = io.StringIO()
                with (
                    contextlib.redirect_stderr(stderr),
                    self.assertRaises(SystemExit) as ctx,
                ):
                    EXPORTER.parse_args([flag, '[invalid'])
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn('invalid regular expression', stderr.getvalue())

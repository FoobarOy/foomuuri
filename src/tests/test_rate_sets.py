"""Unit tests for rate and lograte set output helpers."""
# pylint: disable=import-error

import copy
import unittest
from unittest import mock

import foomuuri


class TestRateAndLograteSets(unittest.TestCase):
    """Test emitting only referenced rate and lograte sets."""

    def setUp(self):
        """Isolate CONFIG, INTERNAL, and OUT."""
        self.cfg = copy.deepcopy(foomuuri.CONFIG)
        self.state = copy.deepcopy(foomuuri.INTERNAL)
        self.state.logrates = {}
        self.out: list[str] = []
        for attr, value in (
            ('CONFIG', self.cfg),
            ('INTERNAL', self.state),
            ('OUT', self.out),
        ):
            self.enterContext(mock.patch.object(foomuuri, attr, value))

    def test_rate_sets_emit_only_referenced_ip_families(self):
        """Emit only IPv4/IPv6 rate sets actually referenced in OUT."""
        r_v4 = foomuuri.Rule(saddr_rate='5/second burst 10')
        r_v6 = foomuuri.Rule(saddr_rate='5/hour burst 10')
        r_unused = foomuuri.Rule(daddr_rate='10/minute')
        r_named_1 = foomuuri.Rule(
            saddr_rate='ct count 4', saddr_rate_name='shared'
        )
        r_named_2 = foomuuri.Rule(
            saddr_rate='ct count 4', saddr_rate_name='shared'
        )
        rules = {('a', 'b'): [r_v4, r_v6, r_unused, r_named_1, r_named_2]}

        foomuuri.assign_rate_names(rules)
        self.assertEqual(r_v4.saddr_rate_name, '_rate_set_1')
        self.assertEqual(r_v6.saddr_rate_name, '_rate_set_2')
        self.assertEqual(r_unused.daddr_rate_name, '_rate_set_3')
        self.assertEqual(r_named_1.saddr_rate_name, 'shared')

        self.out.extend(
            [
                'update @_rate_set_1_4 { ip saddr limit rate 5/s } accept',
                'update @_rate_set_2_6 { ip6 saddr limit rate 5/h } accept',
                'tcp dport 443 add @shared_4 { ip saddr ct count 4 } accept',
            ]
        )
        foomuuri.output_rate_sets(rules)

        self.assertIn('set _rate_set_1_4 {', self.out)
        self.assertNotIn('set _rate_set_1_6 {', self.out)
        self.assertNotIn('set _rate_set_2_4 {', self.out)
        self.assertIn('set _rate_set_2_6 {', self.out)
        self.assertNotIn('set _rate_set_3_4 {', self.out)
        self.assertNotIn('set _rate_set_3_6 {', self.out)
        self.assertEqual(self.out.count('set shared_4 {'), 1)
        self.assertNotIn('set shared_6 {', self.out)

    def test_logrates_emit_only_referenced_chains_and_sets(self):
        """Emit lograte chains and _lograte_set_{4,6} only when referenced."""
        foomuuri.output_logrates()
        self.assertNotIn('set _lograte_set_4 {', self.out)
        self.assertNotIn('set _lograte_set_6 {', self.out)

        self.out.append('tcp dport 22 jump lograte_1')
        self.state.logrates = {
            'lograte_1': (
                'update @_lograte_set_6 { ip6 saddr limit rate 1/s } log',
                'drop',
            ),
            'lograte_2': (
                'update @_lograte_set_4 { ip saddr limit rate 1/s } log',
                'drop',
            ),
        }
        foomuuri.output_logrates()
        self.assertIn('chain lograte_1 {', self.out)
        self.assertNotIn('chain lograte_2 {', self.out)
        self.assertNotIn('set _lograte_set_4 {', self.out)
        self.assertIn('set _lograte_set_6 {', self.out)

    def test_lograte_deduplication_and_shared_optimize_jumps(self):
        """Deduplicate identical (log_nft, statement) and keep shared chain."""
        r1 = foomuuri.Rule(statement='drop', log='')
        r2 = foomuuri.Rule(statement='drop', log='')
        r3 = foomuuri.Rule(statement='accept', log='')

        s1 = foomuuri.rule_statement('pub', 'loc', r1, 4)
        s2 = foomuuri.rule_statement('pub', 'loc', r2, 4)
        s3 = foomuuri.rule_statement('pub', 'loc', r3, 4)

        self.assertEqual(s1, 'jump lograte_1')
        self.assertEqual(s2, 'jump lograte_1')
        self.assertEqual(s3, 'jump lograte_2')
        self.assertEqual(len(self.state.logrates), 2)

        # Conditional jump + unconditional jump sharing lograte_1,
        # plus unconditional-only lograte_2.
        self.out.extend(
            [
                'chain pub-loc_4 {',
                f'tcp dport 22 {s1}',
                s2,
                '}',
                'chain other_4 {',
                s3,
                '}',
            ]
        )
        foomuuri.optimize_jumps()
        foomuuri.output_logrates()

        # Unconditional jumps inlined; conditional lograte_1 chain still kept;
        # fully-inlined lograte_2 chain omitted.
        self.assertIn('tcp dport 22 jump lograte_1', self.out)
        self.assertEqual(self.out.count('chain lograte_1 {'), 1)
        self.assertNotIn('chain lograte_2 {', self.out)
        self.assertIn('drop', self.out)
        self.assertIn('accept', self.out)

    def test_return_log_with_log_rate_uses_goto_and_inlines_unconditional(
        self,
    ):
        """'return log' uses goto so return exits the caller, not lograte_N."""
        r_cond = foomuuri.Rule(statement='return', log='')
        r_uncond = foomuuri.Rule(statement='return', log='uncond')
        s_cond = foomuuri.rule_statement('pub', 'loc', r_cond, 4)
        s_uncond = foomuuri.rule_statement('pub', 'loc', r_uncond, 4)
        self.assertEqual(s_cond, 'goto lograte_1')
        self.assertEqual(s_uncond, 'goto lograte_2')

        self.out.extend(
            [
                'chain pub-loc_4 {',
                f'tcp dport 22 {s_cond}',
                s_uncond,
                'accept',
                '}',
            ]
        )
        foomuuri.optimize_jumps()
        foomuuri.optimize_final_rules()
        foomuuri.output_logrates()

        self.assertIn('tcp dport 22 goto lograte_1', self.out)
        self.assertIn('chain lograte_1 {', self.out)
        self.assertNotIn('chain lograte_2 {', self.out)
        self.assertNotIn('accept', self.out)
        self.assertIn('return', self.out)

    def test_rate_sets_in_special_chains_are_assigned_and_emitted(self):
        """Special chain rate rules get _rate_set_N names and set blocks."""
        r_pre = foomuuri.Rule(
            protocol='tcp',
            dport='80',
            saddr_rate='10/second',
            statement='drop',
        )
        r_rpf = foomuuri.Rule(
            daddr_rate='5/minute',
            daddr_rate_name='rpf_lim',
            statement='accept',
        )
        chain_rules = {
            ('prerouting', 'filter', 'mangle'): [r_pre],
            ('rpfilter', None, None): [r_rpf],
        }
        foomuuri.assign_rate_names({}, chain_rules)
        self.assertEqual(r_pre.saddr_rate_name, '_rate_set_1')
        self.assertEqual(r_rpf.daddr_rate_name, 'rpf_lim')

        foomuuri.output_rule_section_no_header([r_pre], 'prerouting')
        foomuuri.output_rule_section_no_header([r_rpf], 'rpfilter')
        foomuuri.output_rate_sets({}, chain_rules)

        self.assertNotIn('@None_4', '\n'.join(self.out))
        self.assertIn('set _rate_set_1_4 {', self.out)
        self.assertIn('set _rate_set_1_6 {', self.out)
        self.assertIn('set rpf_lim_4 {', self.out)
        self.assertIn('set rpf_lim_6 {', self.out)

    def test_global_rate_combines_with_per_address_rate(self):
        """Emit both per-address rate and global_rate on the same rule."""
        rule = foomuuri.Rule(
            protocol='tcp',
            dport='25',
            saddr_rate='10/second',
            global_rate='100/second',
            statement='accept',
        )
        rules = {('public', 'localhost'): [rule]}
        foomuuri.assign_rate_names(rules)
        self.assertEqual(
            foomuuri.rule_rate_limit(rule, 4),
            'update @_rate_set_1_4 { ip saddr limit rate 10/second } '
            'limit rate 100/second ',
        )


class TestNetmaskToAnd(unittest.TestCase):
    """Test netmask_to_and() validation and formatting."""

    def test_valid_masks(self):
        """Return expected IPv4/IPv6 bitmask expressions for valid masks."""
        self.assertEqual(foomuuri.netmask_to_and('', 4, 'f:1: '), '')
        self.assertEqual(
            foomuuri.netmask_to_and('24 56', 4, 'f:1: '),
            'and 255.255.255.0 ',
        )
        self.assertEqual(
            foomuuri.netmask_to_and('24 56', 6, 'f:1: '),
            'and ffff:ffff:ffff:ff00:: ',
        )
        self.assertEqual(
            foomuuri.netmask_to_and('0 0', 4, 'f:1: '), 'and 0.0.0.0 '
        )
        self.assertEqual(
            foomuuri.netmask_to_and('32 128', 6, 'f:1: '),
            'and ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff ',
        )

    @mock.patch('foomuuri.fail', side_effect=SystemExit)
    def test_invalid_garbage_and_unicode_digits_rejected(self, fail_mock):
        """Reject extra/garbage tokens, out-of-range masks, and Unicode."""
        for bad in (
            '24',
            '24 foo 56',
            '24 56 extra',
            '/24 56',
            '-1 56',
            '² 56',
            '٢٤ 56',
            '33 56',
            '24 129',
        ):
            with self.subTest(masklist=bad):
                fail_mock.reset_mock()
                with self.assertRaises(SystemExit):
                    foomuuri.netmask_to_and(bad, 4, 'f:2: ')
                fail_mock.assert_called_once_with(
                    f'f:2: Invalid rate_mask: {bad}'
                )

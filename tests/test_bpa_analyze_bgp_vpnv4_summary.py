import json
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import textfsm


ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("Neighbor", "AS", "StPfxrcd")
HEADER = "Neighbor Spk AS MsgRcvd MsgSent TblVer InQ OutQ Up/Down St/PfxRcd\n"
CAPTURE = """RP/0/RP0/CPU0:dgw01.asr#show bgp vpnv4 unicast summary
Wed Dec 23 01:16:30.228 UTC
BGP router identifier 65.97.252.2, local AS number 64812
BGP generic scan interval 60 secs
Non-stop routing is enabled
BGP table state: Active
Table ID: 0x0
BGP table nexthop route policy:
BGP main routing table version 34418108
BGP NSR Initial initsync version 27860411 (Reached)
BGP NSR/ISSU Sync-Group versions 34418108/0
BGP scan interval 60 secs

BGP is operating in STANDALONE mode.


Process       RcvTblVer   bRIB/RIB   LabelVer  ImportVer  SendTblVer  StandbyVer
Speaker        34418108   34418108   34418108   34418108    34418108    34418108

Neighbor        Spk    AS MsgRcvd MsgSent   TblVer  InQ OutQ  Up/Down  St/PfxRcd
24.114.127.46     0 64812   40418   16330 34418108    0    0     3w6d          1
65.97.242.216     0 64812 7820432   32611 34418108    0    0    5d07h      20679
65.97.242.217     0 64812 20400760   32647 34418108    0    0     8w1d      20679
72.139.183.34     0 4264800006   98081   16594 34418108    0    0     4w5d          3
"""


def parse(output):
    path = ROOT / "templates" / "bpa_iosxr_show_bgp_vpnv4_unicast_summary.textfsm"
    with path.open(encoding="utf-8") as template:
        parser = textfsm.TextFSM(template)
        rows = parser.ParseText(output)
    return parser.header, [dict(zip(parser.header, row)) for row in rows]


class BpaVpnv4SummaryTests(unittest.TestCase):
    def run_analysis(self, rows, legacy_string_check=False,
                     script_name="bpa_analyze_bgp_vpnv4_summary.py"):
        provider = Mock()
        provider.get_fields_as_dict_list.return_value = rows
        provider.publish_status.return_value = {"published": True}
        module = types.ModuleType("devpackage.DataProvider")
        module.DeviceDataProvider = Mock(return_value=provider)
        module.CollectionType = types.SimpleNamespace(PRE="pre")
        package = types.ModuleType("devpackage")
        package.DataProvider = module
        globals_ = {"context": {"test": "context"}}
        if legacy_string_check:
            # Model Python 2's str check rejecting Unicode in this Python 3 test.
            globals_["str"] = bytes
        with patch.dict(sys.modules, {"devpackage": package, "devpackage.DataProvider": module}):
            script = runpy.run_path(
                str(ROOT / script_name),
                init_globals=globals_,
            )
            self.assertEqual(script["main"](), {"published": True})
        provider.get_fields_as_dict_list.assert_called_once_with("pre", *FIELDS)
        return provider

    def test_bpa_unicode_values_pass_legacy_string_check(self):
        provider = self.run_analysis([
            {"Neighbor": u"65.97.242.216", "AS": u"64812", "StPfxrcd": u"20764"},
        ], legacy_string_check=True)
        provider.publish_pre_status.assert_called_once_with(True, "VPNv4 BGP analysis passed")
        report = json.loads(provider.add_pre_status_field.call_args.args[1])
        self.assertEqual(report["neighbors"][0]["ReceivedPrefixes"], 20764)
        self.assertEqual(report["neighbors"][0]["Neighbor"], "65.97.242.216")

    def test_supplied_capture(self):
        header, rows = parse(CAPTURE)
        self.assertEqual(tuple(header), FIELDS)
        self.assertEqual(rows, [
            {"Neighbor": "24.114.127.46", "AS": "64812", "StPfxrcd": "1"},
            {"Neighbor": "65.97.242.216", "AS": "64812", "StPfxrcd": "20679"},
            {"Neighbor": "65.97.242.217", "AS": "64812", "StPfxrcd": "20679"},
            {"Neighbor": "72.139.183.34", "AS": "4264800006", "StPfxrcd": "3"},
        ])
        provider = self.run_analysis(rows)
        provider.publish_pre_status.assert_called_once_with(True, "VPNv4 BGP analysis passed")
        field = provider.add_pre_status_field.call_args.args
        self.assertEqual((field[0], field[2], field[3]),
                         ("VPNv4 BGP analysis", "Received-prefix details parsed", "Passed"))
        report = json.loads(field[1])
        self.assertEqual(report["result"], "Passed")
        self.assertEqual(report["summary"], {
            "total_received_prefixes": 41362, "passing_neighbors": 3, "failing_neighbors": 1,
        })
        self.assertEqual([row["ReceivedPrefixes"] for row in report["neighbors"]],
                         [1, 20679, 20679, 3])
        self.assertEqual([row["result"] for row in report["neighbors"]],
                         ["Failed", "Passed", "Passed", "Passed"])
        self.assertEqual(provider.job_execution_log.call_args_list[-1].args[0], field[1])

    def test_threshold_and_non_established_states(self):
        for state, received, passed in (
            ("0", 0, False), ("1", 1, False), ("1!", 1, False),
            ("2", 2, True), ("2!", 2, True),
            ("Active", None, False), ("Idle", None, False),
            ("NoNeg", None, False), ("(NoNeg)", None, False),
        ):
            with self.subTest(state=state):
                _, rows = parse(HEADER + "192.0.2.1 0 64812 1 2 3 0 0 1d {}\n".format(state))
                provider = self.run_analysis(rows)
                result = "Passed" if passed else "Failed"
                provider.publish_pre_status.assert_called_once_with(
                    passed, "VPNv4 BGP analysis {}".format(result.lower())
                )
                report = json.loads(provider.add_pre_status_field.call_args.args[1])
                self.assertEqual(report["neighbors"][0]["ReceivedPrefixes"], received)
                self.assertEqual(report["neighbors"][0]["result"], result)

    def test_empty_and_invalid_data_fail_instead_of_partial_success(self):
        good = {"Neighbor": "192.0.2.1", "AS": "64812", "StPfxrcd": "2"}
        for rows in (
            [], [good, None], [good, {"Neighbor": "192.0.2.2", "AS": "x", "StPfxrcd": "2"}],
            [good, {"Neighbor": "192.0.2.2", "AS": "1", "StPfxrcd": "unknown"}],
            [good, {"Neighbor": "192.0.2.2", "AS": "1", "StPfxrcd": ""}],
        ):
            with self.subTest(rows=rows):
                provider = self.run_analysis(rows)
                provider.publish_pre_status.assert_called_once_with(False, "VPNv4 BGP analysis failed")
                self.assertEqual(provider.add_pre_status_field.call_args.args[3], "Failed")
                message = provider.add_pre_status_field.call_args.args[1]
                self.assertTrue(message)
                self.assertEqual(provider.job_execution_log.call_args.args[0], message)

    def test_rows_without_header(self):
        _, rows = parse(CAPTURE[CAPTURE.index("24.114.127.46"):])
        _, expected = parse(CAPTURE)
        self.assertEqual(rows, expected)

    def test_invalid_field_status_shows_actual_row(self):
        for row in (
            {},
            {"NEIGHBOR": "192.0.2.1", "AS_NUMBER": "64812", "PREFIXES": "2"},
            {"Neighbor": None, "AS": None, "StPfxrcd": None},
            {"Neighbor": "192.0.2.1", "AS": 64812, "StPfxrcd": 2},
        ):
            with self.subTest(row=row):
                provider = self.run_analysis([row])
                message = provider.add_pre_status_field.call_args.args[1]
                self.assertIn("missing or invalid fields", message)
                self.assertIn("received row: {!r}".format(row), message)
                provider.publish_pre_status.assert_called_once_with(
                    False, "VPNv4 BGP analysis failed"
                )

    def test_non_dictionary_status_shows_type_and_value(self):
        provider = self.run_analysis([["192.0.2.1", "64812", "2"]])
        message = provider.add_pre_status_field.call_args.args[1]
        self.assertIn("received list: ['192.0.2.1', '64812', '2']", message)

    def test_empty_result_explains_parser_configuration(self):
        provider = self.run_analysis([])
        message = provider.add_pre_status_field.call_args.args[1]
        self.assertIn("TextFSM fields", message)
        self.assertIn("PRE collection", message)

    def test_rejects_malformed_ipv6_and_wrapped_rows(self):
        for row in (
            "192.0.2.1 0 1 malformed\n",
            "2001:db8::1 0 64812 1 2 3 0 0 1d 2\n",
            "2001:db8::1\n  0 64812 1 2 3 0 0 1d 2\n",
            "192.0.2.1\n  0 64812 1 2 3 0 0 1d 2\n",
            "192.0.2 0 64812 1 2 3 0 0 1d 2\n",
        ):
            with self.subTest(row=row), self.assertRaises(textfsm.TextFSMError):
                parse(HEADER + row)

    def test_trailing_prompt_and_blank_lines(self):
        header, rows = parse(CAPTURE + "\nRP/0/RP0/CPU0:dgw01.asr#\n")
        expected_header, expected_rows = parse(CAPTURE)
        self.assertEqual((header, rows), (expected_header, expected_rows))


class BpaVpnv4SummaryV2Tests(unittest.TestCase):
    def run_analysis(self, rows, legacy_string_check=False):
        return BpaVpnv4SummaryTests.run_analysis(
            self, rows, legacy_string_check,
            script_name="bpa_analyse_bgp_vpnv4_summary_v2.py",
        )

    def test_supplied_capture_all_neighbors_pass(self):
        _, rows = parse(CAPTURE)
        provider = self.run_analysis(rows, legacy_string_check=True)
        provider.publish_pre_status.assert_called_once_with(True, "VPNv4 BGP analysis passed")
        report = json.loads(provider.add_pre_status_field.call_args.args[1])
        self.assertEqual(report["result"], "Passed")
        self.assertEqual(report["summary"], {
            "total_received_prefixes": 41362, "passing_neighbors": 4, "failing_neighbors": 0,
        })
        self.assertTrue(all(row["result"] == "Passed" for row in report["neighbors"]))

    def test_one_prefix_passes_but_any_zero_or_state_fails(self):
        for state, received, passed in (
            ("1", 1, True), ("1!", 1, True), ("0", 0, False), ("0!", 0, False),
            ("Active", None, False), ("Idle", None, False),
            ("NoNeg", None, False), ("(NoNeg)", None, False),
        ):
            with self.subTest(state=state):
                _, rows = parse(
                    HEADER + "192.0.2.1 0 64812 1 2 3 0 0 1d 20764\n"
                    + "192.0.2.2 0 64812 1 2 3 0 0 1d {}\n".format(state)
                )
                provider = self.run_analysis(rows)
                result = "Passed" if passed else "Failed"
                provider.publish_pre_status.assert_called_once_with(
                    passed, "VPNv4 BGP analysis {}".format(result.lower())
                )
                report = json.loads(provider.add_pre_status_field.call_args.args[1])
                self.assertEqual(report["result"], result)
                self.assertEqual(report["neighbors"][1]["ReceivedPrefixes"], received)
                self.assertEqual(report["neighbors"][1]["result"], result)
                self.assertEqual(report["summary"]["failing_neighbors"], 0 if passed else 1)

    def test_empty_and_invalid_rows_fail(self):
        for rows in ([], [None], [{}], [
            {"Neighbor": u"192.0.2.1", "AS": u"64812", "StPfxrcd": u"1"},
            {"Neighbor": u"192.0.2.2", "AS": u"64812", "StPfxrcd": u"unknown"},
        ]):
            with self.subTest(rows=rows):
                provider = self.run_analysis(rows)
                provider.publish_pre_status.assert_called_once_with(False, "VPNv4 BGP analysis failed")
                self.assertEqual(provider.add_pre_status_field.call_args.args[3], "Failed")


if __name__ == "__main__":
    unittest.main()

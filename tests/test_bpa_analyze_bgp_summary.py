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


def parse(output):
    path = ROOT / "templates" / "bpa_iosxr_show_bgp_ipv4_unicast_summary.textfsm"
    with path.open(encoding="utf-8") as template:
        parser = textfsm.TextFSM(template)
        rows = parser.ParseText(output)
    return parser.header, [dict(zip(parser.header, row)) for row in rows]


class BpaBgpSummaryTests(unittest.TestCase):
    def run_analysis(self, rows, legacy_string_check=False):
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
                str(ROOT / "bpa_analyze_bgp_summary.py"),
                init_globals=globals_,
            )
            self.assertEqual(script["main"](), {"published": True})
        provider.get_fields_as_dict_list.assert_called_once_with("pre", *FIELDS)
        return provider

    def test_bpa_unicode_values_pass_legacy_string_check(self):
        rows = [{"Neighbor": u"65.97.242.216", "AS": u"64812", "StPfxrcd": u"20764"}]
        provider = self.run_analysis(rows, legacy_string_check=True)
        provider.publish_pre_status.assert_called_once_with(True, "BGP analysis passed")
        report = json.loads(provider.add_pre_status_field.call_args.args[2])
        self.assertEqual(report, {"result": "Passed", "neighbors": rows})

    def test_template_and_passing_json(self):
        header, rows = parse(
            "Router#show bgp ipv4 unicast summary\n" + HEADER
            + "192.0.2.1 0 4264800006 1 2 3 0 0 5w6d 23\n"
            + "192.0.2.2 0 65534 1 2 3 0 0 5w6d 0!\n"
            + "2001:db8::1\n  0 64812 0 0 0 0 0 00:00:00 Active\n"
            + "192.0.2.3 0 64812 0 0 0 0 0 2w0d (NoNeg)\n"
        )
        self.assertEqual(tuple(header), FIELDS)
        self.assertEqual([row["StPfxrcd"] for row in rows], ["23", "0!", "Active", "(NoNeg)"])
        self.assertEqual(rows[2]["Neighbor"], "2001:db8::1")
        provider = self.run_analysis(rows)
        provider.publish_pre_status.assert_called_once_with(True, "BGP analysis passed")
        field = provider.add_pre_status_field.call_args.args
        self.assertEqual((field[0], field[1], field[3]), ("BGP analysis", "Passed", "Passed"))
        self.assertEqual(json.loads(field[2]), {"result": "Passed", "neighbors": rows})
        self.assertEqual(provider.job_execution_log.call_args_list[-1].args[0], field[2])

    def test_no_positive_prefixes_fail(self):
        for states in (("Active", "Idle", "(NoNeg)"), ("0", "0!", "Idle")):
            with self.subTest(states=states):
                rows = [{"Neighbor": "192.0.2.1", "AS": "64812", "StPfxrcd": state}
                        for state in states]
                provider = self.run_analysis(rows)
                provider.publish_pre_status.assert_called_once_with(False, "BGP analysis failed")
                report = json.loads(provider.add_pre_status_field.call_args.args[2])
                self.assertEqual(report, {"result": "Failed", "neighbors": rows})

    def test_empty_or_invalid_rows_fail(self):
        for rows in ([], [None], [{"Neighbor": "192.0.2.1", "AS": "1", "StPfxrcd": ""}],
                     [{"Neighbor": "192.0.2.1", "AS": "1", "StPfxrcd": "unknown"}],
                     [{"Neighbor": "192.0.2.1", "AS": "x", "StPfxrcd": "1"}]):
            with self.subTest(rows=rows):
                provider = self.run_analysis(rows)
                provider.publish_pre_status.assert_called_once_with(False, "BGP analysis failed")
                self.assertEqual(provider.add_pre_status_field.call_args.args[3], "Failed")

    def test_template_rejects_malformed_rows(self):
        for row in ("192.0.2.1 0 1 malformed\n", "2001:db8::1\n  malformed\n"):
            with self.subTest(row=row), self.assertRaises(textfsm.TextFSMError):
                parse(HEADER + row)

    def test_incomplete_wrapped_neighbor_fails_analysis(self):
        _, rows = parse(HEADER + "192.0.2.1 0 1 1 1 1 0 0 1d 5\n2001:db8::1\n")
        self.assertEqual(len(rows), 2)
        provider = self.run_analysis(rows)
        provider.publish_pre_status.assert_called_once_with(False, "BGP analysis failed")
        self.assertIn("missing or invalid fields", provider.add_pre_status_field.call_args.args[2])


if __name__ == "__main__":
    unittest.main()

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


class BpaBgpSummaryV2Tests(unittest.TestCase):
    def run_analysis(self, inputs, rows, legacy_string_check=False):
        provider = Mock()
        provider.get_fields_as_dict_list.return_value = rows
        provider.publish_status.return_value = {"published": True}
        module = types.ModuleType("devpackage.DataProvider")
        module.DeviceDataProvider = Mock(return_value=provider)
        module.CollectionType = types.SimpleNamespace(PRE="pre")
        package = types.ModuleType("devpackage")
        package.DataProvider = module
        globals_ = {"context": {"INPUTS": inputs}}
        if legacy_string_check:
            globals_["str"] = bytes
        with patch.dict(sys.modules, {"devpackage": package, "devpackage.DataProvider": module}):
            script = runpy.run_path(
                str(ROOT / "test_bpa_analyze_bgp_summary_v2.py"), init_globals=globals_
            )
            self.assertEqual(script["main"](), {"published": True})
        return provider

    def test_template_output_and_annotated_input(self):
        script_path = ROOT / "test_bpa_analyze_bgp_summary_v2.py"
        self.assertIn("#ARGS: minimumRoutes\ndef main(*args):", script_path.read_text(encoding="utf-8"))
        template_path = ROOT / "templates" / "bpa_iosxr_show_bgp_ipv4_unicast_summary.textfsm"
        with template_path.open(encoding="utf-8") as template:
            parser = textfsm.TextFSM(template)
            parsed = parser.ParseText(
                "Neighbor Spk AS MsgRcvd MsgSent TblVer InQ OutQ Up/Down St/PfxRcd\n"
                "192.0.2.1 0 64812 1 2 3 0 0 1d 10\n"
                "192.0.2.2 0 64812 1 2 3 0 0 1d 11\n"
            )
        rows = [dict(zip(parser.header, row)) for row in parsed]
        provider = self.run_analysis('{"minimumRoutes":"10"}', rows)
        provider.publish_pre_status.assert_called_once_with(True, "BGP analysis passed")
        report = json.loads(provider.add_pre_status_field.call_args.args[1])
        self.assertEqual([row["StPfxrcd"] for row in report["neighbors"]], ["10", "11"])

    def test_strict_threshold_and_unicode_fields(self):
        for threshold, counts, passed in (
            ("10", ("10", "9", "Active"), False),
            ("10", ("10", "11", "Idle"), True),
            (0, ("0!", "1!", "(NoNeg)"), True),
            (1, ("0", "1!", "NoNeg"), False),
        ):
            with self.subTest(threshold=threshold, counts=counts):
                rows = [{"Neighbor": u"192.0.2.1", "AS": u"64812", "StPfxrcd": state}
                        for state in counts]
                provider = self.run_analysis(
                    json.dumps({"minimumRoutes": threshold}), rows, legacy_string_check=True
                )
                provider.get_fields_as_dict_list.assert_called_once_with("pre", *FIELDS)
                result = "Passed" if passed else "Failed"
                provider.publish_pre_status.assert_called_once_with(
                    passed, "BGP analysis {}".format(result.lower())
                )
                field = provider.add_pre_status_field.call_args.args
                self.assertEqual(field[3], result)
                self.assertEqual(json.loads(field[1]), {
                    "result": result, "minimumRoutes": int(threshold), "neighbors": rows,
                })

    def test_missing_and_invalid_input_fails_without_reading_neighbors(self):
        for inputs in (None, "", "{", "null", "[]", "{}", '{"minimumRoutes": null}',
                       '{"minimumRoutes": true}', '{"minimumRoutes": -1}',
                       '{"minimumRoutes": 1.5}', '{"minimumRoutes": " "}',
                       '{"minimumRoutes": "-1"}', '{"minimumRoutes": "1.5"}'):
            with self.subTest(inputs=inputs):
                provider = self.run_analysis(inputs, [])
                provider.get_fields_as_dict_list.assert_not_called()
                provider.publish_pre_status.assert_called_once_with(False, "BGP analysis failed")
                field = provider.add_pre_status_field.call_args.args
                self.assertIn("minimumRoutes", field[1])
                self.assertEqual(field[3], "Failed")

    def test_empty_or_invalid_rows_fail_even_after_a_matching_neighbor(self):
        good = {"Neighbor": "192.0.2.1", "AS": "64812", "StPfxrcd": "11"}
        invalid_rows = (
            [], [good, None], [good, {"Neighbor": "192.0.2.2", "AS": "64812"}],
            [good, {"Neighbor": "192.0.2.2", "AS": "x", "StPfxrcd": "11"}],
            [good, {"Neighbor": "192.0.2.2", "AS": "64812", "StPfxrcd": "unknown"}],
        )
        for rows in invalid_rows:
            with self.subTest(rows=rows):
                provider = self.run_analysis('{"minimumRoutes":"10"}', rows)
                provider.publish_pre_status.assert_called_once_with(False, "BGP analysis failed")
                self.assertEqual(provider.add_pre_status_field.call_args.args[3], "Failed")


if __name__ == "__main__":
    unittest.main()

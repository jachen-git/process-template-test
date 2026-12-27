"""BPA pre-check for IOS XR show bgp ipv4 unicast summary."""

import json

import devpackage.DataProvider as DeviceDataProvider


dp = DeviceDataProvider.DeviceDataProvider(context)
ctype = DeviceDataProvider.CollectionType
FIELDS = ("Neighbor", "AS", "StPfxrcd")
# BPA can return Python 2 unicode values rather than byte strings.
STRING_TYPES = (type(""), type(u""))


def main(*args):
    dp.job_execution_log("Analyzing show bgp ipv4 unicast summary")
    rows = dp.get_fields_as_dict_list(ctype.PRE, *FIELDS)
    records = []
    errors = []
    positive = False

    if not rows:
        errors.append("No BGP neighbor information found in output")
    else:
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                errors.append("Row {} is not a field dictionary".format(index))
                continue
            missing = [
                field for field in FIELDS
                if not isinstance(row.get(field), STRING_TYPES) or not row[field].strip()
            ]
            if missing:
                errors.append("Row {} has missing or invalid fields: {}".format(
                    index, ", ".join(missing)
                ))
                continue
            record = {field: row[field].strip() for field in FIELDS}
            state = record["StPfxrcd"]
            if any(char not in "0123456789" for char in record["AS"]):
                errors.append("Invalid AS in row {}: {}".format(index, record["AS"]))
                continue
            if state not in ("Active", "Idle", "NoNeg", "(NoNeg)"):
                prefixes = state[:-1] if state.endswith("!") else state
                if not prefixes or any(char not in "0123456789" for char in prefixes):
                    errors.append("Invalid StPfxrcd in row {}: {}".format(index, state))
                    continue
                if int(prefixes) > 0:
                    positive = True
            records.append(record)

    if errors:
        for error in errors:
            dp.add_pre_status_field("BGP analysis", "NOK", error, "Failed")
        dp.publish_pre_status(False, "BGP analysis failed")
        return dp.publish_status()

    result = "Passed" if positive else "Failed"
    report = json.dumps({"result": result, "neighbors": records}, indent=2)
    dp.job_execution_log(report)
    dp.add_pre_status_field("BGP analysis", result, report, result)
    dp.publish_pre_status(positive, "BGP analysis {}".format(result.lower()))
    return dp.publish_status()

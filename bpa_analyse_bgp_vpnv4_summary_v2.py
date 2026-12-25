"""BPA VPNv4 pre-check: every neighbor must receive at least one prefix."""

import devpackage.DataProvider as DeviceDataProvider
import simplejson


dp = DeviceDataProvider.DeviceDataProvider(context)
ctype = DeviceDataProvider.CollectionType
FIELDS = ("Neighbor", "AS", "StPfxrcd")
# BPA can return Python 2 unicode values rather than byte strings.
STRING_TYPES = (type(""), type(u""))


def fail(message):
    dp.job_execution_log(message)
    dp.add_pre_status_field("VPNv4 BGP analysis", message, "Pre check failed", "Failed")
    dp.publish_pre_status(False, "VPNv4 BGP analysis failed")
    return dp.publish_status()


def main(*args):
    dp.job_execution_log("Analyzing show bgp vpnv4 unicast summary: all neighbors need at least 1 prefix")
    rows = dp.get_fields_as_dict_list(ctype.PRE, *FIELDS)
    dp.job_execution_log("PRE fields {}: {}".format(FIELDS, rows))
    if not rows:
        return fail("No VPNv4 neighbors found; check the command's TextFSM fields and PRE collection")

    records = []
    total_prefixes = 0
    passing_neighbors = 0
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            return fail("Row {} is not a field dictionary; received {}: {!r}".format(
                index, type(row).__name__, row
            ))
        missing = [field for field in FIELDS
                   if not isinstance(row.get(field), STRING_TYPES) or not row[field].strip()]
        if missing:
            return fail("Row {} has missing or invalid fields: {}; received row: {!r}".format(
                index, ", ".join(missing), row
            ))
        record = {field: row[field].strip() for field in FIELDS}
        if any(char not in "0123456789" for char in record["AS"]):
            return fail("Invalid AS in row {}: {}".format(index, record["AS"]))
        state = record["StPfxrcd"]
        received = None
        if state not in ("Active", "Idle", "NoNeg", "(NoNeg)"):
            prefixes = state[:-1] if state.endswith("!") else state
            if not prefixes or any(char not in "0123456789" for char in prefixes):
                return fail("Invalid StPfxrcd in row {}: {}".format(index, state))
            received = int(prefixes)
            total_prefixes += received
        passed = received is not None and received >= 1
        passing_neighbors += int(passed)
        record["ReceivedPrefixes"] = received
        record["result"] = "Passed" if passed else "Failed"
        records.append(record)

    passed = passing_neighbors == len(records)
    result = "Passed" if passed else "Failed"
    report = simplejson.dumps({
        "result": result,
        "summary": {
            "total_received_prefixes": total_prefixes,
            "passing_neighbors": passing_neighbors,
            "failing_neighbors": len(records) - passing_neighbors,
        },
        "neighbors": records,
    })
    dp.job_execution_log(report)
    dp.add_pre_status_field("VPNv4 BGP analysis", report, "Received-prefix details parsed", result)
    dp.publish_pre_status(passed, "VPNv4 BGP analysis {}".format(result.lower()))
    return dp.publish_status()

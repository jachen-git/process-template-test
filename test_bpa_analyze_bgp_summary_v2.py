"""BPA IPv4 BGP pre-check with a configurable received-prefix threshold."""

import devpackage.DataProvider as DeviceDataProvider
import simplejson


dp = DeviceDataProvider.DeviceDataProvider(context)
ctype = DeviceDataProvider.CollectionType
FIELDS = ("Neighbor", "AS", "StPfxrcd")
STRING_TYPES = (type(""), type(u""))
INTEGER_TYPES = (type(0), type(10 ** 30))


def fail(message):
    dp.job_execution_log(message)
    dp.add_pre_status_field("BGP analysis", message, "Pre check failed", "Failed")
    dp.publish_pre_status(False, "BGP analysis failed")
    return dp.publish_status()


#ARGS: minimumRoutes
def main(*args):
    dp.job_execution_log("Analyzing show bgp ipv4 unicast summary")
    try:
        inputs = simplejson.loads(context.get("INPUTS"))
    except (TypeError, ValueError):
        return fail("Invalid or missing script inputs; set minimumRoutes to a non-negative integer")
    if not isinstance(inputs, dict) or "minimumRoutes" not in inputs:
        return fail("Missing minimumRoutes input; set it to a non-negative integer")

    threshold = inputs["minimumRoutes"]
    if isinstance(threshold, STRING_TYPES):
        threshold = threshold.strip()
        if not threshold or any(char not in "0123456789" for char in threshold):
            return fail("minimumRoutes must be a non-negative integer")
        threshold = int(threshold)
    elif isinstance(threshold, bool) or not isinstance(threshold, INTEGER_TYPES) or threshold < 0:
        return fail("minimumRoutes must be a non-negative integer")

    rows = dp.get_fields_as_dict_list(ctype.PRE, *FIELDS)
    if not rows:
        return fail("No BGP neighbors found; check the TextFSM fields and PRE collection")

    records = []
    passed = False
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            return fail("Row {} is not a field dictionary: {!r}".format(index, row))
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
        if state not in ("Active", "Idle", "NoNeg", "(NoNeg)"):
            prefixes = state[:-1] if state.endswith("!") else state
            if not prefixes or any(char not in "0123456789" for char in prefixes):
                return fail("Invalid StPfxrcd in row {}: {}".format(index, state))
            if int(prefixes) > threshold:
                passed = True
        records.append(record)

    result = "Passed" if passed else "Failed"
    report = simplejson.dumps({
        "result": result, "minimumRoutes": threshold, "neighbors": records,
    })
    dp.job_execution_log(report)
    dp.add_pre_status_field("BGP analysis", report, "Received prefixes must exceed minimumRoutes", result)
    dp.publish_pre_status(passed, "BGP analysis {}".format(result.lower()))
    return dp.publish_status()

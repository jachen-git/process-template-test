# IPv4 interface status analysis

Parse Cisco IOS XR `show ipv4 interface brief` captures with TextFSM and
analyze interface status using Python 3.10 or newer. The included
`IPv4 interface output.txt` is the example capture.

## Setup

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On Windows, if PowerShell activation is restricted, use
`.\.venv\Scripts\python.exe` instead of `python` in the commands below.

## Usage

```powershell
python analyze_interfaces.py "IPv4 interface output.txt"
python analyze_interfaces.py "IPv4 interface output.txt" --format json --output report.json
python analyze_interfaces.py "IPv4 interface output.txt" --format csv --output interfaces.csv
```

The text report shows totals, category counts, unassigned addresses, counts per
VRF, and operationally down or inconsistent interfaces. It also counts and lists
interfaces with an assigned IPv4 address and **both Status and Protocol Up**,
including their address and VRF. `unassigned` interfaces do not match.

JSON includes the summary and every parsed interface, with this matching count
in `summary.up_with_ip` and the matching records in `up_with_ip_interfaces`.
CSV continues to include every interface and its category.
Omit `--output` to print to the console.

| Category | Status / Protocol | Meaning |
| --- | --- | --- |
| `up` | Up / Up | Interface and protocol are up |
| `down` | Down / Down | Operationally down; investigate if expected to be active |
| `shutdown` | Shutdown / Down | Administratively disabled; excluded from the attention list |
| `inconsistent` | Any other supported combination | Status and protocol do not agree |

`unassigned` addresses are counted, not treated as faults: interfaces can be
up without an IPv4 address. A down link is not necessarily a failure without
an expected-state baseline. Shutdowns remain visible in JSON/CSV.

The template is in `templates\iosxr_show_ipv4_interface_brief.textfsm`.
Captures must contain the five-column header including `Vrf-Name`; command
prompts and timestamps before the header are accepted. Use one command
capture per input file. Missing/empty tables, malformed rows, invalid IPv4
addresses, duplicate interfaces, and file errors produce an explicit error
and exit code 2 rather than a partial report. Successful analysis exits 0,
even when interfaces are down.

## BPA process template

For BPA, upload `bpa_analyze_interfaces.py` in the Scripts tab and attach it
as a Script rule to a `show ipv4 interface brief` process-template command.
Configure that command's TextFSM processing with
`templates\bpa_iosxr_show_ipv4_interface_brief.textfsm`. Its field names are
case-sensitive: `status` and `protocol`.
The script uses BPA's `devpackage.DataProvider` and the PRE collection; it
does not import `ipaddress`, `collections`, or the standalone Python TextFSM
package.

The pre-check reports each observed Up/Up, Down/Down, or Shutdown/Down state
once, without counts. Other valid status/protocol combinations are ignored.
Link states are informational and do not fail the check. Missing or invalid
fields and an empty result fail the pre-check. It does not retrieve interface
names, addresses, or VRFs. The BPA runtime supplies `context`; the script is
not a standalone command-line program. Configure the parser to reject
malformed rows rather than silently omit them.

## Tests

```powershell
python -m unittest discover -s tests -v
```

## BPA BGP summary analysis

For `show bgp ipv4 unicast summary`, configure the BPA command's TextFSM
processing with `templates\bpa_iosxr_show_bgp_ipv4_unicast_summary.textfsm`
and attach `bpa_analyze_bgp_summary.py` as a Script rule. The case-sensitive
parser fields are `Neighbor`, `AS`, and `StPfxrcd`. The template supports
wrapped IPv6 neighbors and preserves the `!` policy marker.

The pre-check passes if at least one neighbor has a positive received-prefix
count. It fails if none do, including tables containing only Active, Idle,
NoNeg, or zero counts (`0!` is zero). Empty or invalid parsed data also fails.
The check publishes a JSON report in the execution log and pre-status field:
`{"result": "Passed", "neighbors": [{"Neighbor": "...", "AS": "...",
"StPfxrcd": "..."}]}`. BPA supplies `context` and `devpackage`; this script
is not a standalone command-line program. Configure the parser to reject
malformed rows rather than silently omit them. The script accepts both Python 2
Unicode and byte strings, and Python 3 text strings.

### BPA IPv4 BGP summary with configurable threshold

Upload `test_bpa_analyze_bgp_summary_v2.py` as a separate script. In the
`show bgp ipv4 unicast summary` Script rule, select the existing
`templates\bpa_iosxr_show_bgp_ipv4_unicast_summary.textfsm` template and the
new script. BPA should show its `minimumRoutes` input based on the `#ARGS:`
annotation; enter a non-negative whole number. The BPA 5.0 Process Template
Application guide describes selecting a script and filling its displayed
inputs (page 9); the local BPA Developer Guide 5.1 describes `#ARGS:` and the
`context["INPUTS"]` JSON format (page 32).

The check passes if **any neighbor receives strictly more than** that value.
For example, `minimumRoutes` of `10` fails for 10 prefixes but passes for 11.
Non-established states do not qualify; empty or invalid inputs or parsed
rows fail explicitly. The report includes the threshold and parsed neighbors.
The existing IPv4 script and template are unchanged. BPA execution of the
new script must be validated in the target environment.

## BPA VPNv4 BGP summary analysis

For `show bgp vpnv4 unicast summary`, use the separate TextFSM template
`templates\bpa_iosxr_show_bgp_vpnv4_unicast_summary.textfsm` and upload
`bpa_analyze_bgp_vpnv4_summary.py` in BPA's Scripts tab. Attach it as a Script
rule to that command, with the parsed fields available in the PRE collection.
The case-sensitive fields are `Neighbor`, `AS`, and `StPfxrcd`.
The IPv4 and VPNv4 commands use separate templates and scripts.
The VPNv4 template accepts only single-line IPv4 neighbor rows. IPv6
neighbors, wrapped rows, and malformed rows are rejected explicitly.
It uses a single Start state and does not require the command header.
Non-neighbor lines are ignored; lines beginning with a neighbor-like token
that do not match the row format produce a parser error.

The VPNv4 pre-check passes if **at least one neighbor receives more than
1 prefix**. Each neighbor is also marked Passed or Failed using the same
threshold. Active, Idle, and NoNeg states fail the per-neighbor check and
have `ReceivedPrefixes: null`; numeric counts are integers and `!` markers
are preserved in `StPfxrcd`. Empty or invalid data fails explicitly rather
than publishing a partial success.

The JSON report is published in the execution log and pre-status field.
It includes `result`, `neighbors` (the three parsed fields plus
`ReceivedPrefixes` and `result`), and `summary` with
`total_received_prefixes`, `passing_neighbors`, and `failing_neighbors`.
The total sums counts across neighbors, not unique routes.

For the supplied capture:

| Neighbor | AS | Received prefixes | Result |
| --- | --- | --- | --- |
| 24.114.127.46 | 64812 | 1 | Failed |
| 65.97.242.216 | 64812 | 20679 | Passed |
| 65.97.242.217 | 64812 | 20679 | Passed |
| 72.139.183.34 | 4264800006 | 3 | Passed |

Overall: **Passed**, 41362 received prefixes, 3 passing neighbors, 1 failing.
BPA supplies `context` and `devpackage.DataProvider`; the script is not a
standalone CLI. TextFSM parsing is configured on the BPA command, not run
inside the script. Local tests use real TextFSM and a mocked DataProvider;
the VPNv4 script has also passed BPA validation.

The VPNv4 script follows the supplied working BPA example: it imports
`simplejson`, reads PRE fields, places the JSON in the second argument of
`add_pre_status_field`, and returns `publish_status()`. It logs the retrieved
PRE rows and stops at the first invalid row with a specific status message.
Missing/invalid-field failures include the actual row in the status table's
Value column, so key names, empty values, and numeric versus string values
can be inspected without execution-log access. Non-dictionary failures also
include the returned type. Use this evidence to diagnose the field mapping;
the script does not guess alternative keys or silently accept missing data.
If no neighbors are found, verify that the command is collected as PRE and
that its template exposes exactly `Neighbor`, `AS`, and `StPfxrcd`. Upload
both the updated template and script together. A TextFSM error occurs before
the script; check the command's parser logs if no script-entry log appears.
The returned row revealed Python 2 Unicode values (`u'...'`), which the
original `isinstance(value, str)` check incorrectly rejected.
The VPNv4 script accepts both byte strings and Unicode strings in Python 2,
and text strings in Python 3; it does not encode or alter the field values.
The `u` prefix is a representation marker, not part of the neighbor or count.

### VPNv4 v2: all neighbors must receive routes

Upload `bpa_analyse_bgp_vpnv4_summary_v2.py` as a separate BPA script and
attach it instead of the original Script rule when this policy is needed.
Reuse `templates\bpa_iosxr_show_bgp_vpnv4_unicast_summary.textfsm` and the
same PRE fields. The existing script and template are unchanged.

V2 passes only when **every parsed neighbor receives at least 1 prefix**.
One prefix (including `1!`) passes; any zero count or non-established state
fails the overall check, even if other neighbors receive many routes.
Empty or invalid data still fails. V2 retains the Unicode handling, diagnostic
messages, and JSON report format of the BPA-validated original script.
For the supplied four-neighbor capture, v2 reports Passed with 4 passing
neighbors, 0 failing neighbors, and 41362 total received prefixes.
V2 has local test coverage and has also passed BPA validation.

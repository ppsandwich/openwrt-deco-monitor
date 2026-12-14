# OpenWrt Deco monitoring package: implementation handover

Prepared 14 December 2026. Copy this file into the new package repository as its implementation brief. It is self-contained; no previous conversation or temporary test files are required.

## Objective and scope

Build a standalone OpenWrt package, provisionally `deco-monitor`, which reads status and client information from a TP-Link Deco mesh in AP mode. Expose a sanitised, cached `deco.status` ubus method for LuCI. The `luci-theme-sandwich` repository now consumes the version 1 contract below; implement it exactly so the two repositories work together.

The theme integration is implemented independently of the backend. It does not authenticate to Deco or ship a collector. The new package must work without the Sandwich theme and must not replace OpenWrt's DHCP, network, firewall or wireless configuration. Initial scope is monitoring only: no reboot, client blocking, Wi-Fi configuration, firmware installation or cloud control.

Target the same OpenWrt 25.12.x / ucode-based LuCI environment as the theme (theme development target: 25.12.6). Confirm the actual router firmware, architecture, free storage and RAM before selecting dependencies or building/deploying an APK. The live test below ran from a Linux workstation, not OpenWrt; SDK compilation and router runtime compatibility have not been established.

## User's network and verified results

OpenWrt is the router; all Decos are in Access Point mode. The user reports one XE75 Pro, two X55s, one X50 Pro and one X20-4G. The XE75 Pro is the main Deco, currently `192.168.68.173`. This is a deployment-specific address, not a package default. Recommend a DHCP reservation before ongoing polling.

A local authenticated read-only test succeeded on 14 December 2026:

| Name | Model reported by API | IP | Hardware | Firmware | Client entries |
| --- | --- | --- | --- | --- | --- |
| Office | XE75Pro | 192.168.68.173 | 2.0 | 1.5.0 Build 20260603 Rel. 15804 | 17 |
| Garage | X55 | 192.168.68.248 | 1.0 | 1.6.7 Build 25031412 Rel. 48241 | 11 |
| Bedroom | X50Pro | 192.168.68.155 | 1.0 | 1.4.9 Build 20250110 Rel. 65349 | 15 |

All three returned `group_status: connected` and `inet_status: online`. Garage and Bedroom reported the Office node as their parent and both `band2_4` and `band5` backhaul types. Garage returned numeric backhaul signal values of -41 dBm (2.4 GHz) and -54 dBm (5 GHz). Bedroom returned signal levels, but no numeric dBm values. Do not convert those levels into invented dBm.

There were 43 entries across the three client-list responses. The second X55 and X20-4G did not appear in the device list. Do not infer they were offline, defective or incompatible: investigate their mesh membership/power/connectivity with the user. Do not invent placeholder nodes for the missing devices.

Client responses included name, IP, MAC, online flag, wired/wireless type, connection band, interface (`main` observed), device category and upload/download values. No per-client RSSI was returned. Wired LAN machines appeared under Office: a wired client returned by Deco is not proof it is physically plugged into that AP.

The test authenticated as `admin` with the owner password, read one device list and one client list per returned MAC, then invoked logout. No network settings were changed. The temporary password file was deleted. Obtain credentials again through the agent environment's secure secret input; never ask for a password in ordinary chat or commit one to the repository. The current local IPs and node names in this document are intentional deployment context; use synthetic addresses/MACs and names in public fixtures.

## Reference implementation and local API

The successful probe used the community Home Assistant integration's `TplinkDecoApi`, adapting only Home Assistant's SSL helper and default constants for a standalone Python process. Dependencies were `aiohttp`, `pycryptodome` and `cryptography`. Home Assistant itself is unnecessary for the standalone collector.

Reference repository: <https://github.com/amosyuen/ha-tplink-deco>

Reference revision inspected during this work: `70063847a1284da7591a71e6cc3c6be2972b6272`. The initial probe downloaded `main`; the exact initial download was not commit-pinned, so do not describe this revision as a byte-for-byte verified probe artifact. Begin with a pinned revision, review it and retain its MIT licence/attribution if copying code. The repository's maintainer directs future development to <https://github.com/dkwolf1/ha-deco>; assess newer work before selecting a dependency. Do not track `main` or download executable code at router runtime.

Useful source files, relative to the pinned reference:

- `custom_components/tplink_deco/api.py`: login, encryption, device/client queries, session recovery.
- `custom_components/tplink_deco/exceptions.py`: failure categories.
- `custom_components/tplink_deco/system_log.py`: imported enum; logging/export itself is outside initial scope.
- `README.md`: attributes, authentication caveats and firmware-specific polling behaviour.

Reference API source: <https://github.com/amosyuen/ha-tplink-deco/blob/70063847a1284da7591a71e6cc3c6be2972b6272/custom_components/tplink_deco/api.py>

HTTP at `http://192.168.68.173` worked. `/` redirects through HTML to `/webpages/index.html`. JavaScript uses `/cgi-bin/luci/;stok=`. The Deco API is unofficial and firmware-dependent. Requests are POSTs, including reads. The following are plaintext payloads *before* protocol encryption:

| Endpoint suffix | Form query | Payload / purpose |
| --- | --- | --- |
| `/login` with empty stok | `keys` | `{"operation":"read"}` obtains password RSA key |
| `/login` with empty stok | `auth` | `{"operation":"read"}` obtains signing key and sequence |
| `/login` with empty stok | `login` | `{"operation":"login","params":{"password":"<RSA encrypted password>"}}` |
| `/admin/device` | `device_list` | `{"operation":"read"}` |
| `/admin/client` | `client_list` | `{"operation":"read","params":{"device_mac":"<node MAC from device_list>"}}` |
| `/admin/system` | `logout` | `{"operation":"logout"}`; session cleanup only |

For authenticated calls use the returned stok in the path and session cookie. Device and client results are nested at `result.device_list` and `result.client_list` after decrypting the response. Preserve the reference's RSA/AES/signing, encoding and cookie behaviour; plain JSON plus a password is insufficient. The implementation generates AES key/IV values, encrypts compact JSON, signs with its sequence-dependent protocol and decodes the encrypted response. Some other models use a legacy outer-session handshake; it was not required to establish this test's result. Do not claim untested models work.

Use owner credentials with username `admin`. Manager credentials are not a substitute. Owner app logins can invalidate monitoring sessions and monitoring logins can invalidate the app session. Explain this during setup, retain sessions between polls and avoid login loops. A manager account can be used for routine app access. Do not retry incorrect passwords repeatedly; stop authentication attempts until configuration changes or an explicit retry after a backoff.

The reference warns that some X20 firmware briefly disrupts wireless backhaul while handling `device_list`. This is not verified for the user's X20-4G. Start with conservative polling: clients every 60 seconds, topology every 300 seconds, a 15-second per-request timeout, bounded retries/backoff and one serial worker per mesh. Make topology polling configurable, including startup/manual-only mode. UI page loads and extra browser tabs must never increase Deco polling frequency.

## Package architecture

Recommended initial structure (agent may choose implementation details after checking SDK dependencies):

```text
Makefile
files/etc/config/deco
files/etc/init.d/deco-monitor
files/usr/libexec/deco-monitor/…       collector and normaliser
files/usr/libexec/rpcd/deco            cached status method, or equivalent native ubus service
files/usr/share/rpcd/acl.d/…           package-owned ACLs if needed
README.md
LICENSE and third-party notices
tests/fixtures/…                      sanitised protocol and contract fixtures
```

Use procd for lifecycle and restart/backoff. A Python collector is the shortest route from the verified protocol, but measure its installed size and memory usage. Confirm every Python/crypto dependency exists in the target feeds. A smaller implementation is acceptable only if protocol and error handling remain tested. There is no requirement to install Home Assistant, Node.js or a browser on OpenWrt.

Provide UCI configuration for enabled state, main host, credential file path, client/topology intervals, timeouts and explicit TLS policy. Start disabled/unconfigured. Put credentials in a root-readable file (0600), read them without argv/env exposure and never include them in UCI-readable status output. Use a dedicated service identity with minimum filesystem access where practical. Restrict host input to the intended local management endpoint; reject embedded credentials and redirects to a different host. Prefer HTTPS when supported; any self-signed certificate override must be deliberate, not silently global. HTTP worked in the test but is not equivalent to authenticated TLS.

Poll independently of LuCI. Atomically replace a sanitised cache in `/var/run/deco-monitor/` (tmpfs) and have `deco.status` return that cache promptly without a network request. Bound response size, node/client counts and execution time. Do not use flash for frequent snapshots. Keep credentials, cookies, AES material and stok out of the cache, ubus output and logs. Error messages should be safe categories, not raw response dumps or URLs containing stok.

On failures retain the last successful data with its original timestamps and mark `partial` or `error`. Missing client data is `null`, never an empty list or zero. A valid empty list means a successful query returned no clients. When a previously known node disappears, do not leave it marked currently online: either omit it with the fresh mesh inventory or retain explicitly historical/unknown data under a partial snapshot. Parent identity is not a physical-port guarantee. Do not sum client rates into WAN throughput; LAN traffic and firmware accounting differ.

## Version 1 dashboard contract (normative)

Command: `ubus call deco status '{}'`. Object: `deco`. Method: `status`. No arguments. Return the object directly (not wrapped in `result`, `data` or `status`). The browser uses its existing LuCI session and never receives Deco credentials.

The example below uses synthetic data. Timestamps are UNIX **seconds**, not milliseconds; rates are **bytes per second**, not bits or cumulative counters.

```json
{
  "schema_version": 1,
  "state": "ok",
  "updated_at": 1797220800,
  "nodes_updated_at": 1797220800,
  "stale_after": 180,
  "topology_stale_after": 900,
  "nodes": [
    {
      "mac": "02:00:00:00:00:01",
      "name": "Example office",
      "model": "XE75Pro",
      "ip": "192.0.2.10",
      "role": "main",
      "online": true,
      "firmware": "example firmware",
      "backhaul": [],
      "backhaul_signal_dbm": {},
      "clients_updated_at": 1797220800,
      "clients": [
        {
          "mac": "02:00:00:00:01:01",
          "name": "Example laptop",
          "ip": "192.0.2.20",
          "connection": "5GHz",
          "rx_bytes_per_second": null,
          "tx_bytes_per_second": null
        }
      ]
    }
  ]
}
```

Required root fields:

- `schema_version`: integer `1`. Additive fields are allowed; incompatible changes require a new version and theme update.
- `state`: `ok`, `partial`, `error`, `unconfigured` or `disabled`. `ok` means successful required queries within their allowed ages. `partial` means some required information is missing/failed. `error` means no current collection succeeded; cached nodes may remain. No credentials/configured host details are needed for disabled/unconfigured responses.
- `updated_at`: oldest successful client timestamp represented in the snapshot, or `null` before any successful query. Never advance it on a failure. Account for missing lists through `partial` even if other timestamps are recent.
- `nodes_updated_at`: last successful topology query timestamp, or `null`.
- `stale_after`: positive seconds for client freshness; default 180. `topology_stale_after`: positive seconds for topology freshness; default 900. Configure them consistently with polling intervals.
- `nodes`: array, including `[]` when no inventory has been retrieved. Each MAC identifies one node; no duplicate node MACs.

Node fields: `mac` is required; normalise MACs to uppercase colon-separated form. `name`, `model`, `ip` and `firmware` are strings or null. `role` is `main`, `satellite` or null. `online` is boolean or null; use mesh connection status, not internet reachability. `backhaul` is an array containing known values `wired`, `2.4GHz`, `5GHz`, `6GHz`; unknown is `[]`. `backhaul_signal_dbm` maps those wireless band names to real numeric dBm values, omitting unavailable bands. `clients_updated_at` is the last successful query time for this node, or null. `clients` is an array of currently reported clients, or null when unknown. Retained arrays from failed polls must keep their old timestamp and set root state `partial`/`error`.

Client fields: `mac` required; `name` and `ip` strings or null; `connection` one of `wired`, `2.4GHz`, `5GHz`, `6GHz` or null; `rx_bytes_per_second`/`tx_bytes_per_second` non-negative finite numbers or null. Download/rx and upload/tx are from the client's perspective. Zero is valid; unavailable is null. Do not expose `online: false` historical clients in this connected-client list.

Normalisation mapping from verified raw responses:

| Contract | Raw source / rule |
| --- | --- |
| node.name | decoded `custom_nickname` when present, otherwise `nickname`; do not base64-decode ordinary nickname text indiscriminately |
| node.model / ip / firmware | `device_model` / `device_ip` / `software_ver` |
| node.role | `master` → `main`, `slave` → `satellite` |
| node.online | `group_status == connected`; explicitly map known disconnected values, unknown → null; keep `inet_status` separate |
| node.backhaul | `connection_type` array, map `band2_4`, `band5`, `band6`, `wired` |
| node.backhaul_signal_dbm | `signal_strength` only; never `signal_level` |
| node.clients | `client_list` fetched with this node's MAC |
| client.name / ip / mac | decoded `name` / `ip` / canonicalised `mac` |
| client.connection | `connection_type` mapping as above |
| client.rx / tx | `down_speed` / `up_speed` after unit verification |

The reference integration labels the raw speeds as kilobytes per second, but the live probe did not verify their scale against measured traffic. Establish the firmware's units (including 1000 versus 1024) with source evidence and a controlled transfer before populating normalised rates. Until then return null. Do not multiply by a guessed factor. The theme converts bytes/second to decimal Mbit/s using `value * 8 / 1000000`.

The theme deliberately suppresses all rates and labels status as last reported when root state is partial/error, either timestamp is missing/expired, or the router timestamp is more than 60 seconds ahead of the browser. Individual client rates are also suppressed if their node's client timestamp is expired or the node is not reported online. It deduplicates the total client count by MAC across nodes, but per-node lists retain reported associations (roaming can temporarily overlap). It does not add Deco clients to local router Wi-Fi associations, avoiding double-counting and incorrect wired/wireless assumptions.

## Theme integration and ownership

In `luci-theme-sandwich` 0.1.2:

- `htdocs/luci-static/resources/sandwich/deco.js` declares `deco.status`, validates the basic contract and renders the panel.
- `htdocs/luci-static/resources/view/status/include/05_sandwich.js` loads the cache during existing overview polling and preserves expanded client lists.
- `root/usr/share/rpcd/acl.d/luci-theme-sandwich-deco.json` grants **read-only** access to `deco.status` under the `luci-theme-sandwich-deco` ACL group. No UCI, file, exec or write permissions.
- The theme has no hard package dependency; absent/denied RPC shows an unavailable message and leaves native status sections working.

Do not install files owned by the theme. If the package needs independent ACLs or a configuration page, give those distinct names. Privileged administrator sessions normally have wildcard access; restricted accounts need the relevant read ACL assigned explicitly. Test both permitted and denied sessions. Never put the password file in a broadly readable UCI namespace or make status publicly accessible.

## Implementation sequence and acceptance checks

1. Inspect target router resources and SDK feeds. Pin/review the protocol source and licences; port the read-only subset into an independently testable library.
2. Implement authentication/session reuse and synthetic protocol tests. Never log raw encrypted/auth responses, decrypted secrets or passwords. Verify wrong-password handling without exhausting device attempts.
3. Implement normalisation and the contract, with fixtures for these three observed models and explicit unknown fields. Keep X20-4G and second X55 compatibility unconfirmed until tested.
4. Add procd/UCI lifecycle, safe credential setup, scheduled polling, atomic cache and `deco.status`. Add documented restart/reconfigure behaviour and cleanup on removal.
5. Build with the target SDK, install on the actual router and verify `ubus call deco status '{}'`. Validate resource use and LuCI ACLs. Do not conflate successful compilation with device validation.
6. Install theme 0.1.2 and validate the real dashboard, then exercise stop/restart, login conflict, unreachable Deco, timeout, partial client failure and recovery. Multiple LuCI tabs must read the same cache without extra Deco logins/polls.

Required tests: zero versus unknown, duplicate/roaming MACs, disconnected node, unknown band/model, missing dBm, numeric strings normalised safely, malformed responses, unavailable rates, failed/partial queries, stale timestamps, service restart with no cache, schema version handling, hostile device names, no secret fields in RPC/cache/logs, no unauthorised read/write, deterministic packaging and uninstall/upgrade preservation of user config. Measure polling impact, especially with wireless backhaul; increase intervals if disruption occurs.

Success means the standalone service runs under procd on the user's router, returns a fresh version 1 snapshot, and the existing theme renders actual node/client data without changing network settings. Document supported model/firmware combinations as tested evidence, not a blanket Deco compatibility claim. The package implementation, SDK build and live OpenWrt deployment remain the new agent's work.

## Supporting references

- Deco AP mode: <https://www.tp-link.com/uk/support/faq/1842/>
- Community integration, fields and known caveats: <https://github.com/amosyuen/ha-tplink-deco>
- LuCI RPC implementation (`rpc.declare`, `reject`, `expect`): <https://github.com/openwrt/luci/blob/master/modules/luci-base/htdocs/luci-static/resources/rpc.js>
- rpcd source and plugin examples: <https://git.openwrt.org/project/rpcd.git>
- OpenWrt procd source: <https://git.openwrt.org/project/procd.git>

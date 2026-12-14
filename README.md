# Deco monitor for OpenWrt

A standalone, read-only Deco mesh collector for OpenWrt 25.12.x. It polls the main
Deco independently of LuCI and exposes a sanitised version 1 snapshot through:

```sh
ubus call deco status '{}'
```

The package starts disabled. It does not modify DHCP, firewall, wireless or network
configuration. The Sandwich theme is optional; its existing `deco.status`
integration consumes the same cache. No Home Assistant installation is required.

## Build

Use the SDK for the router's actual release and target. Check `ubus call system
board`, `df -h` and `free` before installing. The Python and crypto dependencies
need materially more space than the small monitoring package itself.

```sh
scripts/build-sdk.sh /absolute/path/to/extracted-openwrt-sdk
```

This uses the SDK's pinned package feed, builds the APK for that target
and copies it to `dist/` with a SHA-256 checksum. Runtime dependencies are
`python3-light`, `python3-urllib`, `python3-openssl`, `python3-codecs`,
`python3-cryptodome`, `rpcd` and `uci`. No code is downloaded at runtime.

Local tests:

```sh
python3 -m venv .venv
.venv/bin/pip install pycryptodome==3.18.0
PYTHONPATH=files/usr/libexec/deco-monitor .venv/bin/python -m unittest discover -s tests -v
```

See [the deployment record](docs/deployment.md) for the actual build and router
validation results. Successful packaging alone is not proof of device support.

## Install and configure

Copy the APK to `/tmp/` on the router. A locally built APK is not signed by the
OpenWrt release key; verify its checksum before installing that local file:

```sh
apk add --allow-untrusted /tmp/deco-monitor-0.1.0-r3.apk
```

Create `/etc/deco-monitor/password` as root, with directory mode `0700` and file
mode `0600`. It must contain only the owner password, optionally followed by a
newline. Use a secure file transfer or a private interactive editor. Never put the
password in a command argument, environment variable, UCI option or chat message.
Symlinks, non-regular files, non-root ownership and other file modes are rejected.
The username is always `admin`; manager credentials cannot collect this data.

Example for a Deco that supports trusted HTTPS:

```sh
uci set deco.main.host='https://192.168.1.2'
uci set deco.main.enabled='1'
uci commit deco
/etc/init.d/deco-monitor enable
/etc/init.d/deco-monitor restart
ubus call deco status '{}'
```

Replace the example address with the main Deco's local address. Set a DHCP
reservation. Only literal RFC1918 IPv4 or ULA IPv6 addresses are accepted; hostnames,
embedded credentials, custom ports, paths and redirects are refused. If the device
redirects to HTTPS, configure HTTPS directly. Certificate verification is enabled
by default. A self-signed exception requires `verify_tls='0'`; it applies only to
this collector, and certificate pinning is not implemented. HTTP requires both
an `http://` host and explicit `allow_http='1'`. Protocol encryption over HTTP
does not provide authenticated TLS.

Owner app logins can invalidate the collector's session and vice versa. Use a
manager account for routine app access if appropriate. Incorrect-password or
login-refusal responses suspend authentication until the service is restarted.
Correct the credential file before restarting; repeated manual restarts can still
exhaust the device's login allowance. Other failures back off to at most one poll
cycle per hour, with no immediate retries. Sessions persist between polls, and
normal shutdown attempts logout.

## Polling and status

| UCI option | Default | Meaning |
| --- | --- | --- |
| `enabled` | `0` | Enable collection |
| `host` | empty | Explicit local HTTP or HTTPS origin |
| `credential_file` | `/etc/deco-monitor/password` | Private owner-password file |
| `client_interval` | `60` | Minimum seconds between completed cycles |
| `topology_interval` | `300` | Seconds between topology attempts; `0` means startup/manual only |
| `timeout` | `15` | Per-request wall-clock timeout in seconds |
| `verify_tls` | `1` | Validate HTTPS certificate |
| `allow_http` | `0` | Explicitly permit HTTP |
| `stale_after` | `180` | Client freshness limit |
| `topology_stale_after` | `900` | Topology freshness limit |

Client intervals below 60 seconds and nonzero topology intervals below 300 seconds
are rejected. Freshness limits must be at least twice their polling intervals.
Changing UCI settings requires a reload or restart. A restart also performs a
manual topology refresh. In startup-only mode, topology eventually becomes stale
and status stays partial until another manual refresh. A failed startup topology
attempt is retried after 300 seconds, backing off with collection failures.

There is one serial worker, a 120-second cycle budget checked between node calls,
a 15-second default deadline per request, at most 32 nodes and 512 clients per
node, a 2 MiB response limit and a 4 MiB cache limit. Reaching a bound produces a
partial/error result rather than silently reporting a complete truncated mesh.

The root-owned service reads the credential file and writes a private tmpfs cache
under `/var/run/deco-monitor/`. It uses root so rpcd and the collector can share
private files without making credentials or snapshots world-readable. No listener
or write-capable RPC is added. Errors log fixed categories only, never raw responses,
URLs, names or credentials. Cache writes use atomic replacement. Runtime bytecode
writes are disabled. Frequent snapshots never write to flash.

Failures retain previously successful client lists and their original timestamps;
unknown lists are `null`, successful empty lists are `[]`. Fresh inventory removes
nodes that disappeared. Known disconnected nodes are not shown online. Internet
status does not determine mesh connection status. Numeric signal levels are never
converted to invented dBm. Client rates remain `null` until firmware units are
verified with a controlled transfer. Roaming MACs are preserved across nodes;
consumers should deduplicate their total count. Wired associations and parent
identity do not identify a physical port.

Some X20 firmware reportedly disrupts wireless backhaul during topology queries.
Compatibility and polling impact on the X20-4G are unconfirmed. Use startup-only
mode if necessary and monitor the mesh during initial setup. Missing devices are
not automatically labelled offline or incompatible.

## Access, upgrades and removal

`deco-monitor` is the package-owned rpcd ACL group. It grants only read access to
`deco.status`. Assign it explicitly to restricted LuCI accounts as needed. Existing
Sandwich permissions can also grant this method. Installation and removal restart rpcd to register or remove the method; existing LuCI
sessions may need to reconnect. No anonymous access, configuration
write, file or execution permissions are added. Repeated page loads read the same
cache and cannot initiate a Deco request.

The package declares `/etc/config/deco` and `/etc/deco-monitor/password` as user
configuration. Upgrades preserve modifications using APK's configuration handling;
review any `.apk-new` file. The password is intentionally not shipped in the APK.
Back up custom credential paths separately. To stop or remove:

```sh
/etc/init.d/deco-monitor stop
/etc/init.d/deco-monitor disable
apk del deco-monitor
```

Removal cleans the runtime cache. User credentials are not deliberately deleted;
remove `/etc/deco-monitor/password` yourself if retiring the integration. Do not
use a purge option if you intend to preserve configuration.

## Compatibility and provenance

The protocol is unofficial and firmware-dependent. The legacy outer-session
handshake, remote configuration, cloud control, reboot, blocking and firmware
installation are outside this package's scope. See [THIRD_PARTY.md](THIRD_PARTY.md)
for pinned source review and licensing, and
[the original handover](deco-package-handover.md) for the normative dashboard
contract and the earlier workstation probe. Synthetic fixtures use example
addresses and names; they are not device recordings.

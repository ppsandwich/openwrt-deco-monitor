# Build and deployment record

Validated on 14 December 2026. This records the tests performed, not blanket
compatibility with every Deco model or firmware.

## Target and build

- Router: Raspberry Pi 400, OpenWrt 25.12.6, revision `r33311-981c978eff`.
- Target: `bcm27xx/bcm2711`; feed architecture: `aarch64_cortex-a72`.
- Kernel: `6.12.112`; APK reports the CPU architecture as `aarch64`.
- Matching official SDK archive SHA-256:
  `d5faf36e92bc7311f138607606e8dd9fc4a6bda3fcf5277b0a5647515758df8e`.
- SDK base feed: `64900e756efa667774214f9c6b17c113222e01f7`.
- SDK packages feed: `093d551675b1119a06ef224d419905e8d6b2af1a`.
- Build host: Ubuntu 24.04; GNU awk and ncurses development prerequisites installed.
- Final package: `deco-monitor-0.1.0-r3.apk`. See `dist/SHA256SUMS` for its checksum.

The SDK builds the package with `NO_DEPS=1`: this service ships Python source and
shell scripts, so its runtime dependencies do not need recompilation. Dependency
metadata comes from the matching pinned feeds; the router installed its dependencies
from the official 25.12.6 binary feeds. The installed Python version is 3.13.18
and PyCryptodome is 3.18.0. Host tests also passed using PyCryptodome 3.18.0.

## Live results

`ubus call deco status '{}'` returned schema version 1, state `ok`, three online
nodes and 45 unique clients during the recorded sample. Counts can change normally.

| Model | Reported firmware | Reported clients |
| --- | --- | --- |
| XE75Pro | 1.5.0 Build 20260603 Rel. 15804 | 17 |
| X55 | 1.6.7 Build 25031412 Rel. 48241 | 13 |
| X50Pro | 1.4.9 Build 20250110 Rel. 65349 | 15 |

Main/satellite roles and wireless backhaul bands were returned correctly. The X55
reported numeric signal strength; the X50Pro did not, and its dBm map remained
empty. All client rates remained null. The second X55 and X20-4G were absent from
the returned inventory; their status and compatibility remain unconfirmed.

The deployed endpoint uses HTTP with the explicit `allow_http` option enabled,
as in the handover's successful probe. This is not authenticated TLS. HTTPS
interoperability and certificate handling were not tested against this mesh.
The credential file is root-owned mode 0600 in a mode 0700 directory.

## Verification

- 22 host tests cover synthetic RSA/AES/signing, session reuse, logout,
  incorrect-password suppression, redirect refusal, response limits, deadlines,
  malformed responses, RPC session metadata, sanitisation, stale timestamps,
  missing/empty lists, partial failure/recovery, disappearing nodes, roaming MACs,
  unknown fields, private credentials and the read-only ACL.
- Real rpcd registration and disabled state were checked before enabling polling.
- Direct RPC and HTTP `/ubus` calls were tested. Anonymous and ungranted sessions
  were denied; a session granted only `deco.status` succeeded. A write permission
  check was denied. Temporary test sessions were destroyed.
- Five successive RPC calls took approximately 1.13 seconds in total and returned
  identical snapshots. RPC does not import or invoke the network collector.
- Stop retained historical data with `state: error`. Start and upgrade returned to
  fresh `state: ok`; the procd service is enabled at boot.
- Removal/reinstallation preserved a deliberately modified UCI configuration and
  a synthetic credential file, while removing the runtime cache. Reinstallation
  and upgrades with the real configuration also preserved both configuration and
  credentials. The final upgrade hook stops the old collector before replacement.
- The installed Sandwich `deco.js` exactly matched the repository's 0.1.2 renderer.
  A JSDOM integration check rendered the actual snapshot's three nodes and
  suppressed unknown rates. No browser visual inspection was performed.
- Repeated clean SDK builds produced the same final APK SHA-256:
  `bab613021655a9a00ef832ae59f8d634fce30954f909b76299662ba05450d7bf`.
- Package contents include no password or Python bytecode. RPC/cache fields are
  allowlisted and logs contain fixed error categories rather than raw responses.

## Resource observations and remaining validation

The APK is approximately 23 KiB. Installing the service and its previously absent
runtime dependencies increased overlay usage by approximately 18.7 MiB, leaving
22.3 MiB free on this router. Collector RSS was approximately 26 MiB and the
three-node cache was 7,501 bytes. These are observed samples, not upper bounds.

Wrong passwords, session conflicts, timeouts and partial-query failures were tested
synthetically rather than deliberately disrupting the live mesh. Repeated live
collection and clean session logout/restart succeeded. Long-term stability,
wireless backhaul impact, router reboot, X20-4G compatibility, TLS deployment and
traffic-rate unit calibration remain unverified. The service uses conservative
60-second client and 300-second topology intervals; startup-only topology is
available if polling affects a device.

## Topology integration update

Sandwich 0.1.3 was subsequently built and deployed on 14 December 2026. The main
network topology now includes Deco access points with expandable reported-client
branches, collapsed by default following the user’s preference update. Disclosure state survives polling; stale associations
are labelled. The diagram uses the existing cached status request and makes no
additional Deco requests. Lines do not claim physical ports or parent mesh paths.

All 30 theme tests and the reproducible release/staging checks passed. The three
deployed frontend files matched their source SHA-256 hashes. The installed renderer
processed the live snapshot as three topology nodes and 45 reported clients in
JSDOM. Browser visual inspection was not performed.

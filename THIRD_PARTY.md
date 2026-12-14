# Protocol provenance

The RSA block encoding, decimal AES key/IV convention, AES-CBC envelope, MD5 signing
input, endpoint payloads and sysauth cookie handling in `protocol.py` are adapted
from Amos Yuen and contributors' MIT-licensed ha-tplink-deco implementation:

https://github.com/amosyuen/ha-tplink-deco/tree/70063847a1284da7591a71e6cc3c6be2972b6272

Its licence is retained in `LICENSE.protocol`. The rest of this package uses the
repository's GPL version 3 licence. PyCryptodome is a separately packaged runtime
dependency; no third-party executable is fetched by the collector.

The successor was also reviewed at revision
`cffae0361e2463ceed680614dde72eaa9c7fc939`:
https://github.com/dkwolf1/ha-deco/tree/cffae0361e2463ceed680614dde72eaa9c7fc939

It adds certificate pinning and safer HTTP errors, among other changes. This
package implements category-only errors, verified TLS by default and refusal of
all redirects. Certificate pinning and the legacy outer-session protocol are not
implemented. Selecting the smaller read-only protocol avoids importing Home
Assistant, wireless configuration, reboot or log-export methods. PyCryptodome
provides both RSA and AES, avoiding a second crypto library and aiohttp.

The handover's workstation probe was not pinned byte-for-byte to this source.
Synthetic tests validate encryption, padding, signature length, cookie reuse,
read-only operations and failed-login suppression. They do not establish model
or firmware compatibility; see the deployment record for live results.

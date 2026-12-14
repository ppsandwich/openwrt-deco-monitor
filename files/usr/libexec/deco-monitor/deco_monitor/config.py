"""UCI configuration and private credential loading."""
import ipaddress
import os
import stat
import subprocess
from urllib.parse import urlsplit

DEFAULTS = {'enabled': '0', 'host': '', 'credential_file': '/etc/deco-monitor/password',
            'client_interval': '60', 'topology_interval': '300', 'timeout': '15',
            'verify_tls': '1', 'allow_http': '0', 'stale_after': '180',
            'topology_stale_after': '900'}


def uci():
    result = {}
    for key, default in DEFAULTS.items():
        process = subprocess.run(['/sbin/uci', '-q', 'get', 'deco.main.' + key],
                                 capture_output=True, text=True, timeout=2, check=False)
        result[key] = process.stdout.strip() if process.returncode == 0 else default
    return result


def validate(raw):
    cfg = dict(DEFAULTS, **raw)
    for key in ('enabled', 'verify_tls', 'allow_http'):
        if cfg[key] not in ('0', '1'):
            raise ValueError('invalid_config')
        cfg[key] = cfg[key] == '1'
    for key, lower, upper in (('client_interval', 60, 86400), ('topology_interval', 0, 86400),
                              ('timeout', 1, 60), ('stale_after', 60, 259200),
                              ('topology_stale_after', 60, 259200)):
        cfg[key] = int(cfg[key])
        if not lower <= cfg[key] <= upper:
            raise ValueError('invalid_config')
    if cfg['topology_interval'] and cfg['topology_interval'] < 300:
        raise ValueError('invalid_config')
    if cfg['stale_after'] < 2 * cfg['client_interval'] or cfg['topology_stale_after'] < 2 * cfg['topology_interval']:
        raise ValueError('invalid_config')
    if cfg['host']:
        parts = urlsplit(cfg['host'])
        address = ipaddress.ip_address(parts.hostname or '')
        local = (ipaddress.ip_network('10.0.0.0/8'), ipaddress.ip_network('172.16.0.0/12'),
                 ipaddress.ip_network('192.168.0.0/16'), ipaddress.ip_network('fc00::/7'))
        if (parts.scheme not in ('http', 'https') or parts.username or parts.password
                or parts.path not in ('', '/') or parts.query or parts.fragment
                or '%' in cfg['host'] or not any(address in net for net in local)):
            raise ValueError('invalid_host')
        if parts.port not in (None, 80, 443):
            raise ValueError('invalid_port')
        if parts.scheme == 'http' and not cfg['allow_http']:
            raise ValueError('http_requires_opt_in')
        cfg['host'] = cfg['host'].rstrip('/')
    if not os.path.isabs(cfg['credential_file']):
        raise ValueError('invalid_credential_path')
    return cfg


def credential(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'r') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('credential_permissions')
        value = source.read(1025).rstrip('\r\n')
        if not value or len(value) > 1024 or '\n' in value or '\r' in value or '\x00' in value:
            raise ValueError('invalid_credential')
        return value

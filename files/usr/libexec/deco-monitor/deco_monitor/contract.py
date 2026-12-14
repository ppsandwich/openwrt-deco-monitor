"""Allowlisted normalisation. No raw protocol objects enter the cache."""
import base64
import ipaddress
import math
import re

BANDS = {'wired': 'wired', 'band2_4': '2.4GHz', 'band5': '5GHz', 'band6': '6GHz'}
MAX_NODES = 32
MAX_CLIENTS = 512
MAX_CACHE = 4 * 1024 * 1024


def text(value):
    if not isinstance(value, str):
        return None
    return ''.join(c for c in value if c.isprintable())[:256]


def name(value):
    if isinstance(value, str):
        try:
            value = base64.b64decode(value, validate=True).decode('utf-8')
        except (ValueError, UnicodeError):
            pass
    return text(value)


def mac(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}', value):
        raise ValueError('invalid_mac')
    return value.replace('-', ':').upper()


def ip(value):
    try:
        return str(ipaddress.ip_address(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def number(value):
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError, OverflowError):
        return None


def rows(value, limit):
    if not isinstance(value, list) or len(value) > limit or any(not isinstance(x, dict) for x in value):
        raise ValueError('invalid_list')
    return value


def nodes(value, previous=()):
    old = {n['mac']: n for n in previous}
    result = {}
    for raw in rows(value, MAX_NODES):
        address = mac(raw.get('mac'))
        if address in result:
            raise ValueError('duplicate_node')
        bands = raw.get('connection_type', [])
        if not isinstance(bands, list):
            bands = []
        signal = raw.get('signal_strength', {})
        signal = signal if isinstance(signal, dict) else {}
        dbm = {}
        for source, target in BANDS.items():
            n = number(signal.get(source))
            if target != 'wired' and n is not None and -150 <= n <= 0:
                dbm[target] = n
        known = old.get(address, {})
        result[address] = {
            'mac': address,
            'name': name(raw['custom_nickname']) if raw.get('custom_nickname') else text(raw.get('nickname')),
            'model': text(raw.get('device_model')), 'ip': ip(raw.get('device_ip')),
            'firmware': text(raw.get('software_ver')),
            'role': {'master': 'main', 'slave': 'satellite'}.get(raw.get('role')) if isinstance(raw.get('role'), str) else None,
            'online': {'connected': True, 'disconnected': False, 'offline': False}.get(raw.get('group_status')) if isinstance(raw.get('group_status'), str) else None,
            'backhaul': list(dict.fromkeys(BANDS[x] for x in bands if isinstance(x, str) and x in BANDS)),
            'backhaul_signal_dbm': dbm,
            'clients_updated_at': known.get('clients_updated_at'), 'clients': known.get('clients'),
        }
    return list(result.values())


def clients(value):
    result = {}
    for raw in rows(value, MAX_CLIENTS):
        if raw.get('online') in (False, 0, '0', 'false', 'offline', 'disconnected'):
            continue
        address = mac(raw.get('mac'))
        connection = raw.get('connection_type')
        if isinstance(connection, list):
            connection = connection[0] if len(connection) == 1 else None
        result[address] = {
            'mac': address, 'name': name(raw.get('name')), 'ip': ip(raw.get('ip')),
            'connection': BANDS.get(connection) if isinstance(connection, str) else None,
            # Firmware speed units have not been established by a controlled transfer.
            'rx_bytes_per_second': None, 'tx_bytes_per_second': None,
        }
    return list(result.values())


def empty(state='error', stale_after=180, topology_stale_after=900):
    return {'schema_version': 1, 'state': state, 'updated_at': None,
            'nodes_updated_at': None, 'stale_after': stale_after,
            'topology_stale_after': topology_stale_after, 'nodes': []}


def freshness(snapshot, now):
    """Never refresh timestamps just because RPC was read."""
    if snapshot['state'] in ('disabled', 'unconfigured', 'error'):
        return snapshot
    stamps = [snapshot['nodes_updated_at'], snapshot['updated_at']]
    limits = [snapshot['topology_stale_after'], snapshot['stale_after']]
    if any(t is None or t > now + 60 or now - t > limit for t, limit in zip(stamps, limits)):
        snapshot['state'] = 'partial'
    return snapshot

"""One serial worker; RPC never calls this module."""
import time
from . import contract
from .protocol import ApiError


class Collector:
    def __init__(self, api, cfg, clock=time.time):
        self.api, self.cfg, self.clock = api, cfg, clock
        self.snapshot = contract.empty(stale_after=cfg['stale_after'], topology_stale_after=cfg['topology_stale_after'])
        self.next_topology = 0
        self.failures = 0
        self.category = None
        self.topology_failed = False

    def poll(self, monotonic_now):
        started = time.monotonic()
        success = failed = False
        self.category = None
        if monotonic_now >= self.next_topology:
            try:
                fresh = contract.nodes(self.api.devices(), self.snapshot['nodes'])
                self.snapshot['nodes'] = fresh
                self.snapshot['nodes_updated_at'] = int(self.clock())
                interval = self.cfg['topology_interval']
                self.next_topology = monotonic_now + interval if interval else float('inf')
                success = True
                self.topology_failed = False
            except (ApiError, ValueError) as error:
                failed = True
                self.topology_failed = True
                self.category = error.category if isinstance(error, ApiError) else 'malformed_response'
                # A failed topology query does not delete last-known inventory.
                self.next_topology = monotonic_now + max(300, self.cfg['topology_interval'])
        # A session failure stops the cycle, preventing per-node login loops.
        auth_failed = self.category in ('authentication_refused', 'authentication_blocked', 'session_expired', 'malformed_login')
        for node in self.snapshot['nodes']:
            if auth_failed or time.monotonic() - started >= 120:
                failed = True
                break
            try:
                fresh = contract.clients(self.api.clients(node['mac']))
                node['clients'] = fresh
                node['clients_updated_at'] = int(self.clock())
                success = True
            except (ApiError, ValueError) as error:
                failed = True
                self.category = error.category if isinstance(error, ApiError) else 'malformed_response'
                auth_failed = self.category in ('authentication_refused', 'authentication_blocked', 'session_expired', 'malformed_login')
        timestamps = [n['clients_updated_at'] for n in self.snapshot['nodes'] if n['clients_updated_at'] is not None]
        self.snapshot['updated_at'] = min(timestamps) if timestamps else None
        missing = self.snapshot['nodes_updated_at'] is None or any(n['clients'] is None for n in self.snapshot['nodes'])
        self.snapshot['state'] = 'error' if not success else 'partial' if failed or missing else 'ok'
        # A prior failed topology poll stays partial until topology succeeds again.
        if self.topology_failed and self.snapshot['state'] == 'ok':
            self.snapshot['state'] = 'partial'
        contract.freshness(self.snapshot, int(self.clock()))
        self.failures = min(self.failures + 1, 5) if failed else 0
        return self.snapshot

    def delay(self):
        return min(self.cfg['client_interval'] * 2 ** self.failures, 3600)

"""Bounded atomic tmpfs cache and service entry points."""
import fcntl
import json
import os
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path
from . import config, contract

RUN = Path('/var/run/deco-monitor')
CACHE = RUN / 'status.json'


def write_cache(snapshot, path=CACHE):
    data = json.dumps(snapshot, ensure_ascii=True, allow_nan=False, separators=(',', ':')).encode()
    if len(data) > contract.MAX_CACHE:
        raise ValueError('cache_too_large')
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.status-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def status(path=CACHE, raw=None, now=None):
    try:
        cfg = config.validate(config.uci() if raw is None else raw)
        if not cfg['enabled']:
            return contract.empty('disabled')
        if not cfg['host']:
            return contract.empty('unconfigured')
        with path.open('rb') as source:
            data = source.read(contract.MAX_CACHE + 1)
        if len(data) > contract.MAX_CACHE:
            raise ValueError('cache_too_large')
        snapshot = json.loads(data)
        if snapshot['schema_version'] != 1 or snapshot['state'] not in ('ok', 'partial', 'error', 'disabled', 'unconfigured'):
            raise ValueError('invalid_schema')
        return contract.freshness(snapshot, int(time.time()) if now is None else now)
    except (OSError, ValueError, KeyError, TypeError):
        return contract.empty('error')


def run():
    from .collector import Collector
    from .protocol import Api
    RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(RUN, 0o700)
    with (RUN / 'lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        try:
            cfg = config.validate(config.uci())
            if not cfg['enabled'] or not cfg['host']:
                write_cache(contract.empty('disabled' if not cfg['enabled'] else 'unconfigured'))
                return
            password = config.credential(cfg['credential_file'])
        except (OSError, ValueError):
            write_cache(contract.empty('unconfigured'))
            return
        api = Api(cfg['host'], password, cfg['timeout'], cfg['verify_tls'])
        worker = Collector(api, cfg)
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        write_cache(worker.snapshot)
        last_error = None
        try:
            while not stop.is_set():
                write_cache(worker.poll(time.monotonic()))
                if worker.category and worker.category != last_error:
                    print('deco-monitor: ' + worker.category, file=sys.stderr, flush=True)
                last_error = worker.category
                if api.blocked:
                    # Stay alive so procd cannot restart a wrong-password login loop.
                    stop.wait()
                else:
                    stop.wait(worker.delay())
        finally:
            worker.snapshot['state'] = 'error'
            write_cache(worker.snapshot)
            api.logout()


def main():
    try:
        if sys.argv[1:] == ['run']:
            run()
        elif sys.argv[1:] == ['list']:
            print('{"status":{}}')
        elif sys.argv[1:] == ['call', 'status']:
            # rpcd supplies JSON on stdin. This method takes no arguments.
            request = json.loads(sys.stdin.read(4097) or '{}')
            # uhttpd injects this metadata after enforcing the session ACL.
            if not isinstance(request, dict) or set(request) - {'ubus_rpc_session'}:
                return 2
            print(json.dumps(status(), allow_nan=False, separators=(',', ':')))
        elif sys.argv[1:] == ['stopped']:
            snapshot = status()
            if snapshot['state'] not in ('disabled', 'unconfigured'):
                snapshot['state'] = 'error'
            write_cache(snapshot)
        else:
            return 2
        return 0
    except Exception:
        # Exception text can include a URL, token or remote-controlled content.
        print('deco-monitor: internal_error', file=sys.stderr)
        return 1

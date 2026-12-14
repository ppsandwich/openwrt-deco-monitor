"""Read-only subset derived from amosyuen/ha-tplink-deco (see THIRD_PARTY.md)."""
import base64
import hashlib
import json
import re
import secrets
import ssl
import signal
import urllib.error
import urllib.parse
import urllib.request
from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad, unpad

MAX_RESPONSE = 2 * 1024 * 1024


class ApiError(Exception):
    def __init__(self, category):
        super().__init__(category)
        self.category = category


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ApiError('redirect_refused')


def rsa_encrypt(key, data):
    n, e = (int(v, 16) for v in key)
    if not 512 <= n.bit_length() <= 4096 or not 3 <= e <= 0xffffffff:
        raise ValueError('invalid_key')
    cipher = PKCS1_v1_5.new(RSA.construct((n, e)))
    size = (n.bit_length() + 7) // 8 - 11
    return ''.join(cipher.encrypt(data[i:i + size]).hex() for i in range(0, len(data), size))


class Api:
    def __init__(self, host, password, timeout=15, verify_tls=True):
        self.host, self.password, self.timeout = host, password, timeout
        context = ssl.create_default_context()
        if not verify_tls:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                                                  urllib.request.HTTPSHandler(context=context))
        self.stok = self.cookie = None
        self.blocked = False
        self.key = self.iv = self.sign_key = self.seq = None

    def post(self, suffix, form, payload, encrypted=True):
        # Socket timeouts alone do not bound a slow, continuously streaming peer.
        def expired(*_):
            raise ApiError('timeout')
        previous = signal.signal(signal.SIGALRM, expired)
        signal.setitimer(signal.ITIMER_REAL, self.timeout)
        try:
            return self._post(suffix, form, payload, encrypted)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous)

    def _post(self, suffix, form, payload, encrypted=True):
        try:
            data = self.encode(payload) if encrypted else json.dumps(payload, separators=(',', ':'))
            headers = {'Content-Type': 'application/json'}
            if self.cookie:
                headers['Cookie'] = self.cookie
            url = f'{self.host}/cgi-bin/luci/;stok={self.stok or ""}{suffix}?form={form}'
            request = urllib.request.Request(url, data=data.encode(), headers=headers, method='POST')
            with self.opener.open(request, timeout=self.timeout) as response:
                for cookie in response.headers.get_all('Set-Cookie', []):
                    match = re.search(r'(?:^|;\s*)(sysauth=[a-fA-F0-9]{1,256})(?:;|$)', cookie)
                    if match:
                        self.cookie = match.group(1)
                body = response.read(MAX_RESPONSE + 1)
            if len(body) > MAX_RESPONSE:
                raise ApiError('response_too_large')
            value = json.loads(body)
            self.check(value, form)
            if encrypted:
                encoded = value.get('data')
                if encoded == '':
                    self.stok = self.cookie = None
                    raise ApiError('session_expired')
                decoded = base64.b64decode(encoded, validate=True)
                value = json.loads(unpad(AES.new(self.key, AES.MODE_CBC, self.iv).decrypt(decoded), 16))
                self.check(value, form)
            return value
        except ApiError:
            raise
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                self.stok = self.cookie = None
                self.blocked = True
                raise ApiError('authentication_refused') from None
            raise ApiError('http_error') from None
        except (OSError, urllib.error.URLError):
            raise ApiError('transport_error') from None
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            raise ApiError('malformed_response') from None

    def check(self, value, form):
        if not isinstance(value, dict):
            raise ApiError('malformed_response')
        code = value.get('error_code', value.get('errorcode', 0))
        if code in (0, '0', ''):
            return
        if form == 'login':
            self.blocked = True
            raise ApiError('authentication_refused')
        if code in (-5002, '-5002'):
            self.stok = self.cookie = None
            raise ApiError('session_expired')
        raise ApiError('api_error')

    def encode(self, payload):
        raw = json.dumps(payload, separators=(',', ':')).encode()
        data = base64.b64encode(AES.new(self.key, AES.MODE_CBC, self.iv).encrypt(pad(raw, 16))).decode()
        digest = hashlib.md5(('admin' + self.password).encode()).hexdigest()
        sign_text = f'k={self.key.decode()}&i={self.iv.decode()}&h={digest}&s={self.seq + len(data)}'
        sign = rsa_encrypt(self.sign_key, sign_text.encode())
        return f'sign={sign}&data={urllib.parse.quote_plus(data)}'

    def login(self):
        if self.blocked:
            raise ApiError('authentication_blocked')
        if self.stok and self.cookie:
            return
        self.key, self.iv = (str(secrets.randbelow(9 * 10**15) + 10**15).encode() for _ in range(2))
        try:
            keys = self.post('/login', 'keys', {'operation': 'read'}, False)['result']['password']
            auth = self.post('/login', 'auth', {'operation': 'read'}, False)['result']
            self.sign_key, self.seq = auth['key'], int(auth['seq'])
            password = rsa_encrypt(keys, self.password.encode())
            self.blocked = True  # Ambiguous login outcomes must not cause login loops.
            result = self.post('/login', 'login', {'operation': 'login', 'params': {'password': password}})
            token = result['result']['stok']
            if not isinstance(token, str) or not re.fullmatch('[a-zA-Z0-9]{1,128}', token) or not self.cookie:
                raise ValueError('invalid_session')
            self.stok = token
            self.blocked = False
        except ApiError:
            raise
        except (ValueError, TypeError, KeyError, OverflowError):
            self.blocked = True
            raise ApiError('malformed_login') from None

    def devices(self):
        self.login()
        try:
            return self.post('/admin/device', 'device_list', {'operation': 'read'})['result']['device_list']
        except (KeyError, TypeError):
            raise ApiError('malformed_response') from None

    def clients(self, address):
        self.login()
        try:
            return self.post('/admin/client', 'client_list', {'operation': 'read', 'params': {'device_mac': address}})['result']['client_list']
        except (KeyError, TypeError):
            raise ApiError('malformed_response') from None

    def logout(self):
        if self.stok:
            try:
                self.post('/admin/system', 'logout', {'operation': 'logout'})
            except ApiError:
                pass
        self.stok = self.cookie = None

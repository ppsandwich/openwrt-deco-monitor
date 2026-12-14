import base64
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import urllib.parse
from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad, unpad
from deco_monitor import config, contract, runtime
from deco_monitor.collector import Collector
from deco_monitor.protocol import Api, ApiError, NoRedirect, rsa_encrypt

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/mesh.json').read_text())
CFG = config.validate({'enabled':'1','host':'https://192.168.1.2'})
CLIENT = {'mac':'02-00-00-00-01-01','name':'RXhhbXBsZQ==','online':True,'connection_type':'band5','down_speed':'0','up_speed':99}


class FakeApi:
    def __init__(self):
        self.inventory = copy.deepcopy(FIXTURE)
        self.fail = set()
        self.calls = []
    def devices(self):
        self.calls.append('devices')
        if 'devices' in self.fail:
            raise ApiError('transport_error')
        return self.inventory
    def clients(self, mac):
        self.calls.append(mac)
        if mac in self.fail:
            raise ApiError('transport_error')
        return [CLIENT]


class ContractTests(unittest.TestCase):
    def test_observed_models_and_unknown_signal(self):
        ns = contract.nodes(FIXTURE)
        self.assertEqual([n['model'] for n in ns], ['XE75Pro','X55','X50Pro'])
        self.assertTrue(ns[0]['online'])  # inet_status must not control mesh status
        self.assertEqual(ns[1]['backhaul_signal_dbm']['5GHz'], -54)
        self.assertEqual(ns[2]['backhaul_signal_dbm'], {})
        self.assertEqual(ns[1]['name'], 'Example garage')
        self.assertIsNone(ns[0]['clients'])

    def test_rates_unknown_even_zero_and_dedupe(self):
        rows = contract.clients([CLIENT, CLIENT, dict(CLIENT, mac='02:00:00:00:01:02', online=False)])
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]['rx_bytes_per_second'])
        self.assertIsNone(rows[0]['tx_bytes_per_second'])
        self.assertEqual(contract.clients([]), [])

    def test_hostile_names_and_allowlist(self):
        raw = dict(FIXTURE[0], nickname='<script>alert(1)</script>\x00', password='SECRET', stok='TOKEN')
        output = contract.nodes([raw])[0]
        self.assertEqual(output['name'], '<script>alert(1)</script>')
        self.assertNotIn('SECRET', json.dumps(output))
        self.assertNotIn('TOKEN', json.dumps(output))
        self.assertEqual(contract.nodes([dict(raw,nickname='Test')])[0]['name'], 'Test')

    def test_unknown_and_disconnected(self):
        ns = contract.nodes([dict(FIXTURE[0],group_status='disconnected',role='future',device_model='Future',connection_type=['future'])])
        self.assertFalse(ns[0]['online'])
        self.assertIsNone(ns[0]['role'])
        self.assertEqual(ns[0]['backhaul'], [])
        self.assertIsNone(contract.number('nan'))
        self.assertIsNone(contract.number(True))
        self.assertEqual(contract.number('0'), 0)

    def test_malformed_and_bounds(self):
        for value in ({}, [None], [dict(FIXTURE[0],mac='bad')], FIXTURE[:1]*2, FIXTURE*32):
            with self.assertRaises(ValueError):
                contract.nodes(value)
        with self.assertRaises(ValueError):
            contract.clients([CLIENT]*513)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()
        self.now = 1000
        self.worker = Collector(self.api, CFG, clock=lambda:self.now)
    def test_partial_keeps_original_timestamp_and_recovers(self):
        first = self.worker.poll(0)
        self.assertEqual(first['state'], 'ok')
        self.assertEqual(first['updated_at'], 1000)
        self.api.fail.add(first['nodes'][1]['mac'])
        self.now = 1060
        second = self.worker.poll(60)
        self.assertEqual(second['state'],'partial')
        self.assertEqual(second['updated_at'],1000)
        self.assertEqual(second['nodes'][0]['clients_updated_at'],1060)
        self.assertEqual(second['nodes'][1]['clients_updated_at'],1000)
        self.api.fail.clear()
        self.now = 1120
        self.assertEqual(self.worker.poll(120)['state'],'ok')
        self.assertEqual(self.api.calls.count('devices'),1)
    def test_total_failure_and_disappearing_node(self):
        first = self.worker.poll(0)
        self.api.fail.update(n['mac'] for n in first['nodes'])
        self.now = 1060
        self.assertEqual(self.worker.poll(60)['state'],'error')
        self.api.fail.clear()
        self.api.inventory = FIXTURE[:1]
        self.now = 1300
        self.assertEqual(len(self.worker.poll(300)['nodes']),1)
    def test_missing_clients_not_empty(self):
        self.api.fail.add('02:00:00:00:00:01')
        result = self.worker.poll(0)
        self.assertIsNone(result['nodes'][0]['clients'])
        self.assertEqual(result['state'],'partial')
    def test_topology_failure_stays_partial(self):
        self.worker.poll(0)
        self.api.fail.add('devices')
        self.now = 1300
        self.assertEqual(self.worker.poll(300)['state'],'partial')
        self.now = 1360
        self.assertEqual(self.worker.poll(360)['state'],'partial')
    def test_startup_only_and_roaming(self):
        worker = Collector(self.api, dict(CFG,topology_interval=0), clock=lambda:1000)
        result = worker.poll(0)
        worker.poll(300)
        self.assertEqual(self.api.calls.count('devices'),1)
        self.assertEqual(len(result['nodes']),3)
        self.assertEqual(len({n['clients'][0]['mac'] for n in result['nodes']}),1)
    def test_no_auth_loop_across_nodes(self):
        self.worker.poll(0)
        with patch.object(self.api,'clients',side_effect=ApiError('session_expired')) as call:
            self.assertEqual(self.worker.poll(60)['state'],'error')
            self.assertEqual(call.call_count,1)


class CacheConfigTests(unittest.TestCase):
    def test_hosts(self):
        for host in ('https://example.com','https://user:pass@192.168.1.2','https://127.0.0.1','https://8.8.8.8','https://192.168.1.2/path','https://192.168.1.2?x=1','http://192.168.1.2','https://192.168.1.2:444'):
            with self.subTest(host=host), self.assertRaises(ValueError):
                config.validate({'host':host})
        self.assertEqual(config.validate({'host':'http://192.168.1.2','allow_http':'1'})['host'],'http://192.168.1.2')
    def test_cache_restart_and_staleness(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'status.json'
            raw = {'enabled':'1','host':'https://192.168.1.2'}
            self.assertEqual(runtime.status(path,raw)['state'],'error')
            snapshot = Collector(FakeApi(),CFG,clock=lambda:1000).poll(0)
            runtime.write_cache(snapshot,path)
            self.assertEqual(path.stat().st_mode & 0o777,0o600)
            self.assertEqual(runtime.status(path,raw,1001)['state'],'ok')
            self.assertEqual(runtime.status(path,raw,1200)['state'],'partial')
            self.assertEqual(runtime.status(path,raw,900)['state'],'partial')
            self.assertEqual(runtime.status(path,{'enabled':'0'},1001)['state'],'disabled')
            snapshot['schema_version']=2
            runtime.write_cache(snapshot,path)
            self.assertEqual(runtime.status(path,raw,1001)['state'],'error')
    def test_credential_rejects_symlink_and_public_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'password'
            path.write_text('synthetic')
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                config.credential(path)
            link=Path(directory)/'link'
            link.symlink_to(path)
            with self.assertRaises(OSError):
                config.credential(link)
    def test_rpc_gateway_session_metadata(self):
        for request, code in (({},0), ({'ubus_rpc_session':'a'*32},0), ({'unexpected':1},2), ([],2)):
            with patch('sys.argv',['monitor','call','status']), patch('sys.stdin',io.StringIO(json.dumps(request))), patch('sys.stdout',io.StringIO()) as output, patch.object(runtime,'status',return_value=contract.empty('disabled')):
                self.assertEqual(runtime.main(),code)
                self.assertNotIn('a'*32,output.getvalue())
                if code==0:
                    self.assertEqual(json.loads(output.getvalue())['schema_version'],1)
    def test_acl_read_only(self):
        acl=json.loads(Path('files/usr/share/rpcd/acl.d/deco-monitor.json').read_text())
        self.assertEqual(acl['deco-monitor']['read'],{'ubus':{'deco':['status']}})
        self.assertNotIn('write',acl['deco-monitor'])


class Response:
    def __init__(self,value,cookie=False):
        from email.message import Message
        self.body=io.BytesIO(json.dumps(value).encode())
        self.headers=Message()
        if cookie:
            self.headers['Set-Cookie']='sysauth=abcdef012345; Path=/'
    def read(self,size): return self.body.read(size)
    def __enter__(self): return self
    def __exit__(self,*args): pass


class ProtocolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rsa=RSA.generate(1024)
        cls.public=[format(cls.rsa.n,'x'),format(cls.rsa.e,'x')]
    def decode_request(self,request,api):
        params=urllib.parse.parse_qs(request.data.decode())
        raw=base64.b64decode(params['data'][0])
        payload=json.loads(unpad(AES.new(api.key,AES.MODE_CBC,api.iv).decrypt(raw),16))
        signature=bytes.fromhex(params['sign'][0])
        size=self.rsa.size_in_bytes()
        plain=b''.join(PKCS1_v1_5.new(self.rsa).decrypt(signature[i:i+size],b'bad') for i in range(0,len(signature),size))
        self.assertIn(f'&s={7+len(params["data"][0])}'.encode(),plain)
        self.assertIn(b'&h=',plain)
        return payload
    def encrypted(self,value,api,cookie=False):
        blob=AES.new(api.key,AES.MODE_CBC,api.iv).encrypt(pad(json.dumps(value).encode(),16))
        return Response({'data':base64.b64encode(blob).decode()},cookie)
    def test_login_session_reuse_read_only_and_logout(self):
        api=Api('https://192.168.1.2','synthetic-password')
        forms=[]
        def open_request(request,timeout):
            form=urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)['form'][0]
            forms.append(form)
            if form=='keys': return Response({'result':{'password':self.public}})
            if form=='auth': return Response({'result':{'key':self.public,'seq':7}})
            payload=self.decode_request(request,api)
            if form=='login':
                password=PKCS1_v1_5.new(self.rsa).decrypt(bytes.fromhex(payload['params']['password']),b'bad')
                self.assertEqual(password,b'synthetic-password')
                return self.encrypted({'error_code':0,'result':{'stok':'testtoken'}},api,True)
            self.assertEqual(request.get_header('Cookie'),'sysauth=abcdef012345')
            self.assertIn(';stok=testtoken/',request.full_url)
            self.assertIn(payload['operation'],('read','logout'))
            return self.encrypted({'error_code':0,'result':{'device_list':FIXTURE,'client_list':[CLIENT]}},api)
        with patch.object(api.opener,'open',side_effect=open_request):
            self.assertEqual(api.devices(),FIXTURE)
            self.assertEqual(api.clients('02:00:00:00:00:01'),[CLIENT])
            api.logout()
        self.assertEqual(forms,['keys','auth','login','device_list','client_list','logout'])
    def test_wrong_password_blocks_further_attempts(self):
        api=Api('https://192.168.1.2','synthetic')
        def open_request(request,timeout):
            if 'form=keys' in request.full_url: return Response({'result':{'password':self.public}})
            if 'form=auth' in request.full_url: return Response({'result':{'key':self.public,'seq':7}})
            return self.encrypted({'error_code':-5002,'result':{'attemptsAllowed':3}},api)
        with patch.object(api.opener,'open',side_effect=open_request) as call:
            for _ in range(3):
                with self.assertRaises(ApiError): api.devices()
            self.assertEqual(call.call_count,3)
    def test_redirect_and_malformed_no_secret_error(self):
        with self.assertRaisesRegex(ApiError,'redirect_refused'):
            NoRedirect().redirect_request(None,None,302,'',{},'http://other/')
        api=Api('https://192.168.1.2','SECRET')
        with patch.object(api.opener,'open',return_value=Response({'error_code':'SECRET'})):
            with self.assertRaisesRegex(ApiError,'api_error') as error:
                api.post('/login','keys',{'operation':'read'},False)
            self.assertNotIn('SECRET',str(error.exception))
    def test_wall_clock_timeout(self):
        api=Api('https://192.168.1.2','synthetic',timeout=0.02)
        with patch.object(api.opener,'open',side_effect=lambda *a,**k:time.sleep(0.2)):
            started=time.monotonic()
            with self.assertRaisesRegex(ApiError,'timeout'):
                api.post('/login','keys',{'operation':'read'},False)
            self.assertLess(time.monotonic()-started,0.15)
    def test_response_limit_and_bad_padding(self):
        api=Api('https://192.168.1.2','synthetic')
        with patch.object(api.opener,'open',return_value=Response({'extra':'x'*(2*1024*1024)})):
            with self.assertRaisesRegex(ApiError,'response_too_large'):
                api.post('/login','keys',{'operation':'read'},False)
        api.key=api.iv=b'1234567890123456'
        api.seq=7
        api.sign_key=self.public
        with patch.object(api.opener,'open',return_value=Response({'data':'invalid encrypted body'})):
            with self.assertRaisesRegex(ApiError,'malformed_response'):
                api.post('/admin/device','device_list',{'operation':'read'})
    def test_rsa_multiblock(self):
        plain=b'x'*250
        ciphertext=bytes.fromhex(rsa_encrypt(self.public,plain))
        cipher=PKCS1_v1_5.new(self.rsa)
        self.assertEqual(b''.join(cipher.decrypt(ciphertext[i:i+128],b'bad') for i in range(0,len(ciphertext),128)),plain)

if __name__=='__main__': unittest.main()

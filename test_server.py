import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
import server

class URLTests(unittest.TestCase):
    def test_valid(self):
        cases = {
            'http://www.tiktok.com/@user/video/123456789?x=1#z': 'https://www.tiktok.com/@user/video/123456789',
            'https://vm.tiktok.com/Zabcdef/': 'https://vm.tiktok.com/Zabcdef/',
            'https://www.instagram.com/reel/Abc_12/?utm=3': 'https://www.instagram.com/reel/Abc_12/',
            'https://www.facebook.com/watch/?v=123456&foo=1': 'https://www.facebook.com/watch/?v=123456',
            'https://fb.watch/abCD-123/': 'https://fb.watch/abCD-123/',
            'https://www.facebook.com/share/r/abc123/': 'https://www.facebook.com/share/r/abc123/',
        }
        for val, expected in cases.items():
            with self.subTest(val=val): self.assertEqual(server.canonical_url(val), expected)

    def test_rejected(self):
        urls = ['https://evil.com/', 'https://instagram.com.evil.com/reel/ABC',
                'http://127.0.0.1/', 'https://www.instagram.com@127.0.0.1/reel/ABC',
                'https://instagram.com:443/reel/ABC', 'https://instagram.com/reel/%2fetc',
                'https://instagram.com/', 'file:///etc/passwd', 'https://youtube.com/watch?v=abcdefghijk',
                'https://facebook.com/watch/?v=123&v=456', 'https://facebook.com/watch/?v=123%0a',
                'https://www.tiktok.com/@someone/video/12 34', 'https://evil.com/#instagram.com']
        for url in urls:
            with self.subTest(url=url), self.assertRaises(ValueError): server.canonical_url(url)

    def test_options_and_command(self):
        with self.assertRaises(ValueError): server.validate_body({'url':'https://fb.watch/abc', 'format':'wav'})
        cmd = server.build_command('https://fb.watch/abc', 'mp4', '720', '/tmp/a')
        self.assertIn('--no-playlist', cmd); self.assertIn('--ignore-config', cmd)
        self.assertEqual(cmd[-2:], ['--', 'https://fb.watch/abc'])
        self.assertIn('height<=720', ' '.join(cmd))
        self.assertIn('--audio-format', server.build_command('https://fb.watch/abc', 'mp3', 'best', '/tmp/a'))

class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True); cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown(); cls.http.server_close(); cls.thread.join()
    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse(); data = r.read(); result = (r.status, dict(r.getheaders()), data); c.close(); return result
    def test_get_unchanged_html(self):
        status, headers, data = self.request('GET', '/')
        self.assertEqual(status, 200); self.assertEqual(data, (server.ROOT / 'index.html').read_bytes())
    def test_mocked_binary_response(self):
        def fake(url, fmt, quality, directory):
            p = Path(directory) / ('download.' + fmt); p.write_bytes(b'fake-media'); return p
        with patch.object(server, 'prepare', fake):
            status, headers, data = self.request('POST', '/api/download', json.dumps({'url':'https://fb.watch/abc', 'format':'mp3', 'quality':'720'}), {'Content-Type':'application/json'})
        self.assertEqual(status, 200); self.assertEqual(data, b'fake-media')
        self.assertEqual(headers['Content-Type'], 'audio/mpeg'); self.assertIn('directdrop.mp3', headers['Content-Disposition'])
    def test_errors_and_origins(self):
        body = json.dumps({'url':'https://evil.example/x', 'format':'mp4', 'quality':'best'})
        self.assertEqual(self.request('POST', '/api/download', body, {'Content-Type':'application/json'})[0], 400)
        self.assertEqual(self.request('POST', '/api/download', body, {'Content-Type':'text/plain'})[0], 415)
        self.assertEqual(self.request('POST', '/api/download', body, {'Content-Type':'application/json','Origin':'https://evil.example'})[0], 403)
        self.assertEqual(self.request('GET', '/', headers={'Host':'evil.example'})[0], 403)
        self.assertEqual(self.request('GET', '/missing')[0], 404)
    def test_prepare_failure(self):
        with patch.object(server, 'prepare', side_effect=RuntimeError('Unavailable')):
            status, _, data = self.request('POST', '/api/download', json.dumps({'url':'https://fb.watch/abc','format':'mp4'}), {'Content-Type':'application/json'})
        self.assertEqual(status, 502); self.assertEqual(json.loads(data)['error'], 'Unavailable')

class ConfigurationTests(unittest.TestCase):
    def test_local_defaults_and_bind_safety(self):
        self.assertEqual(server.configuration({}), ('127.0.0.1', 8000, None))
        self.assertEqual(server.configuration({'PORT':'9000'}), ('127.0.0.1', 9000, None))
        for env in ({'HOST':'0.0.0.0'}, {'RENDER':'false','HOST':'0.0.0.0'}, {'PORT':'65536'}, {'PORT':'-1'}):
            with self.subTest(env=env), self.assertRaises(ValueError): server.configuration(env)
    def test_render_config_and_missing_hostname(self):
        self.assertEqual(server.configuration({'RENDER':'true','PORT':'10000','RENDER_EXTERNAL_HOSTNAME':'My-App.OnRender.Com'}), ('0.0.0.0',10000,'my-app.onrender.com'))
        self.assertEqual(server.configuration({'RENDER':'true','PUBLIC_HOSTNAME':'app.example.com','RENDER_EXTERNAL_HOSTNAME':'default.onrender.com'})[2], 'app.example.com')
        for hostname in ('', 'https://foo.onrender.com', 'foo.onrender.com:443', 'foo..com', 'foo.com.', '*.example.com', 'evil.com@foo.com', '127.0.0.1', 'x.localhost', '-foo.com', 'x.internal'):
            with self.subTest(hostname=hostname), self.assertRaises(ValueError): server.configuration({'RENDER':'true','PUBLIC_HOSTNAME':hostname})
        with self.assertRaises(ValueError): server.configuration({'RENDER':'true','HOST':'127.0.0.1','PUBLIC_HOSTNAME':'example.com'})

class RenderAPITests(APITests):
    @classmethod
    def setUpClass(cls):
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
        cls.http.public_host = 'my-app.onrender.com'
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True); cls.thread.start()
    # Explicitly override local-mode tests inherited from the shared HTTP fixture.
    def test_get_unchanged_html(self):
        for host in ('my-app.onrender.com', 'MY-APP.ONRENDER.COM:443'):
            status, _, data = self.request('GET', '/', headers={'Host':host})
            self.assertEqual(status, 200); self.assertEqual(data, (server.ROOT / 'index.html').read_bytes())
    def test_mocked_binary_response(self):
        def fake(url, fmt, quality, directory):
            p = Path(directory) / ('download.' + fmt); p.write_bytes(b'fake-media'); return p
        with patch.object(server, 'prepare', fake):
            status, headers, data = self.request('POST','/api/download',json.dumps({'url':'https://fb.watch/abc','format':'mp3'}), {'Host':'my-app.onrender.com','Origin':'https://my-app.onrender.com','Content-Type':'application/json','Sec-Fetch-Site':'same-origin'})
        self.assertEqual(status, 200); self.assertEqual(data, b'fake-media'); self.assertEqual(headers['Content-Type'], 'audio/mpeg')
    def test_errors_and_origins(self):
        base = {'Host':'my-app.onrender.com'}
        for headers in ({'Host':'evil.example','X-Forwarded-Host':'my-app.onrender.com'}, {'Host':'localhost'}, {'Host':'my-app.onrender.com:10000'}, {'Host':'my-app.onrender.com','Origin':'https://evil.example','X-Forwarded-Proto':'https'}, {'Host':'my-app.onrender.com','Origin':'http://my-app.onrender.com'}, {'Host':'my-app.onrender.com','Origin':'https://my-app.onrender.com.evil.example'}, {'Host':'my-app.onrender.com','Origin':'null'}):
            with self.subTest(headers=headers): self.assertEqual(self.request('GET','/',headers=headers)[0],403)
        self.assertEqual(self.request('GET','/',headers={**base,'Origin':'https://my-app.onrender.com:443'})[0],200)
        self.assertEqual(self.request('GET','/',headers={'Host':'my-app.onrender.com','Sec-Fetch-Site':'cross-site'})[0],200)
        self.assertEqual(self.request('POST','/api/download','{}',{'Host':'my-app.onrender.com','Sec-Fetch-Site':'cross-site','Content-Type':'application/json'})[0],403)
        self.assertEqual(self.request('POST','/api/download','{}',{'Host':'my-app.onrender.com','Origin':'https://evil.example','Content-Type':'application/json'})[0],403)
    def test_prepare_failure(self):
        with patch.object(server,'prepare',side_effect=RuntimeError('Unavailable')):
            status, _, data = self.request('POST','/api/download',json.dumps({'url':'https://fb.watch/abc','format':'mp4'}),{'Host':'my-app.onrender.com','Origin':'https://my-app.onrender.com','Content-Type':'application/json'})
        self.assertEqual(status,502); self.assertEqual(json.loads(data)['error'],'Unavailable')
    def test_duplicate_host_and_origin_rejected(self):
        for field, values in [('Host',['my-app.onrender.com','evil.example']), ('Origin',['https://my-app.onrender.com','https://evil.example'])]:
            conn = http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=5)
            conn.putrequest('GET','/',skip_host=True)
            if field != 'Host': conn.putheader('Host','my-app.onrender.com')
            for value in values: conn.putheader(field,value)
            conn.endheaders(); response=conn.getresponse(); self.assertEqual(response.status,403); response.read(); conn.close()

class LocalOriginTests(APITests):
    def test_local_same_origin(self):
        host = f'localhost:{self.http.server_port}'
        self.assertEqual(self.request('GET','/',headers={'Host':host,'Origin':'http://'+host})[0],200)
        self.assertEqual(self.request('GET','/',headers={'Host':host,'Origin':'https://'+host})[0],403)
        self.assertEqual(self.request('GET','/',headers={'Host':host,'Origin':'http://evil.example'})[0],403)
        self.assertEqual(self.request('GET','/',headers={'Host':host,'Sec-Fetch-Site':'cross-site'})[0],200)
        self.assertEqual(self.request('POST','/api/download','{}',headers={'Host':host,'Sec-Fetch-Site':'cross-site','Content-Type':'application/json'})[0],403)

if __name__ == '__main__': unittest.main()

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

if __name__ == '__main__': unittest.main()

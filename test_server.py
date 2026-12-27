import http.client
import contextlib
import io
import os
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
import server

ID = 'abcDEF012_-'

class ValidationTests(unittest.TestCase):
    def test_valid_urls_canonicalized(self):
        for url in [f'https://youtube.com/watch?v={ID}&list=PL123', f'https://youtu.be/{ID}?t=12',
                    f'https://m.youtube.com/shorts/{ID}', f'https://www.youtube.com/live/{ID}',
                    f'https://youtube.com/embed/{ID}']:
            with self.subTest(url=url):
                self.assertEqual(server.canonical_url(url), f'https://www.youtube.com/watch?v={ID}')
    def test_invalid_urls(self):
        for url in ['https://youtube.com/playlist?list=123', 'https://youtube.com.evil.com/watch?v='+ID,
                    'https://youtube.com@evil.com/watch?v='+ID, 'https://user:pass@youtube.com/watch?v='+ID,
                    'https://youtube.com:443/watch?v='+ID, 'file://youtube.com/watch?v='+ID,
                    'https://youtube.com/watch?v=bad', 'https://youtube.com/watch?v='+ID+'&v='+ID,
                    'https://youtu.be/'+ID+'/more', 'https://youtube.com/watch?v='+ID+'%0a', None]:
            with self.subTest(url=url), self.assertRaises(server.ClientError): server.canonical_url(url)
    def test_other_platform_urls_canonicalized(self):
        cases = {
            'http://www.tiktok.com/@some.user/video/123456789?lang=en#t': 'https://www.tiktok.com/@some.user/video/123456789',
            'https://m.tiktok.com/@a_b/video/123': 'https://www.tiktok.com/@a_b/video/123',
            'https://vm.tiktok.com/Zabc123/?foo=bar': 'https://vm.tiktok.com/Zabc123/',
            'https://vt.tiktok.com/Zabc123': 'https://vt.tiktok.com/Zabc123/',
            'https://instagram.com/p/Ab_c-12/?igsh=x': 'https://www.instagram.com/p/Ab_c-12/',
            'https://www.instagram.com/reel/Ab123': 'https://www.instagram.com/reel/Ab123/',
            'https://m.instagram.com/reels/Ab123/': 'https://www.instagram.com/reels/Ab123/',
            'https://instagram.com/tv/Ab123/?x=y': 'https://www.instagram.com/tv/Ab123/',
            'https://m.facebook.com/watch/?v=123456&ref=share': 'https://www.facebook.com/watch/?v=123456',
            'https://facebook.com/watch?v=123': 'https://www.facebook.com/watch/?v=123',
            'https://www.facebook.com/reel/123/?mibextid=x': 'https://www.facebook.com/reel/123/',
            'https://www.facebook.com/share/v/Abc123/?foo=bar': 'https://www.facebook.com/share/v/Abc123/',
            'https://www.facebook.com/some.user/videos/123/?foo=bar': 'https://www.facebook.com/some.user/videos/123/',
            'https://fb.watch/Abc123/?x=1': 'https://fb.watch/Abc123/',
        }
        for url, expected in cases.items():
            with self.subTest(url=url):
                self.assertEqual(server.canonical_url(url), expected)
    def test_other_platform_invalid_urls(self):
        for url in [
            'https://tiktok.com.evil.test/@u/video/123', 'https://tiktok.com@evil.test/@u/video/123',
            'https://evil.test@tiktok.com/@u/video/123', 'https://tiktok.com:443/@u/video/123',
            'https://tiktok.com/@u/video/not-a-number', 'https://tiktok.com/@u',
            'https://tiktok.com/@u/video/123/extra', 'https://vm.tiktok.com/',
            'https://vm.tiktok.com/abc/extra', 'https://vt.tiktok.com.evil.test/abc',
            'https://instagram.com.evil.test/reel/abc', 'https://user@instagram.com/p/abc',
            'https://instagram.com:443/p/abc', 'https://instagram.com/stories/user/123',
            'https://instagram.com/p/abc/extra', 'https://instagram.com/p/%2e%2e',
            'https://facebook.com.evil.test/watch?v=123', 'https://user@facebook.com/reel/123',
            'https://facebook.com:443/reel/123', 'https://facebook.com/watch?v=123&v=456',
            'https://facebook.com/watch?v=abc', 'https://facebook.com/watch',
            'https://facebook.com/reel/abc', 'https://facebook.com/share/v/',
            'https://facebook.com/user/videos/123/extra', 'https://fb.watch.evil.test/abc',
            'https://fb.watch/abc/extra', 'https://fb.watch:443/abc',
            'https://facebook.com/reel/123//', 'https://tiktok.com\\@evil.test/@u/video/123',
        ]:
            with self.subTest(url=url), self.assertRaises(server.ClientError):
                server.canonical_url(url)
    def test_platforms_through_api_payload(self):
        for url in ['https://vm.tiktok.com/ABC/', 'https://instagram.com/reel/ABC/',
                    'https://facebook.com/watch/?v=123', 'https://fb.watch/ABC/']:
            for fmt in ('mp4', 'mp3'):
                with self.subTest(url=url, fmt=fmt):
                    canonical, actual_fmt, quality = server.validate_payload({'url': url, 'format': fmt, 'quality': '720'})
                    self.assertEqual((actual_fmt, quality), (fmt, '720'))
                    self.assertTrue(canonical.startswith('https://'))
                    self.assertEqual(server.command(canonical, fmt, quality, '/tmp/d')[-2:], ['--', canonical])
    def test_payload_and_title(self):
        self.assertEqual(server.validate_payload({'url':f'https://youtu.be/{ID}','format':'mp3'})[2], 'best')
        for val in ([], 480, None, '4k'):
            with self.assertRaises(server.ClientError): server.validate_payload({'url':f'https://youtu.be/{ID}','format':'mp4','quality':val})
        self.assertNotIn('/', server.safe_title('../bad / name\r\n'))
    def test_command_safe_and_bounded(self):
        args = server.command('https://www.youtube.com/watch?v='+ID, 'mp4', 'best', '/tmp/d')
        self.assertIn('--no-playlist', args)
        self.assertIn('--ignore-config', args)
        self.assertIn('--max-filesize', args)
        self.assertIn('height<=1080', args[args.index('-f')+1])
        self.assertEqual(args[-2], '--')
    def test_runtime_detection(self):
        with mock.patch('server.shutil.which', side_effect=lambda name: '/usr/bin/node' if name == 'node' else None):
            args = server.command('x', 'mp4', 'best', '/tmp/d')
            self.assertEqual(args[args.index('--js-runtimes') + 1], 'node')
        with mock.patch('server.shutil.which', return_value=None):
            self.assertNotIn('--js-runtimes', server.command('x', 'mp4', 'best', '/tmp/d'))

    def test_portrait_fallback_selector(self):
        for quality in ('480', '720', '1080', 'best'):
            args = server.command('x', 'mp4', quality, '/tmp/d')
            selector = args[args.index('-f') + 1]
            cap = '1080' if quality == 'best' else quality
            self.assertIn('[width<=' + cap + ']', selector)
            self.assertLess(selector.index('[height<=' + cap + ']'), selector.index('[width<=' + cap + ']'))
            self.assertNotIn('/bestvideo+', selector)
            self.assertNotIn('/best/', selector)
            # 1080x1920 portrait fails height<=1080 but passes the later width fallback.
            if cap == '1080':
                self.assertFalse(1920 <= int(cap))
                self.assertTrue(1080 <= int(cap))

    def test_diagnostics_are_actionable_and_sanitized(self):
        cases = [
            ('No supported JavaScript runtime could be found', 'runtime'),
            ('yt-dlp-ejs component missing', 'challenge'),
            ('Requested format is not available', 'quality'),
            ('Sign in to confirm you’re not a bot', 'sign-in'),
            ('HTTP Error 429: Too Many Requests', 'rate limit'),
            ('This video is not available in your country', 'region'),
            ('unknown failure', 'Download failed'),
        ]
        for diagnostic, expected in cases:
            with self.subTest(diagnostic=diagnostic):
                message = server.diagnostic_message(diagnostic + ' https://private.example/secret /tmp/private-path')
                self.assertIn(expected.lower(), message.lower())
                self.assertNotIn('private-path', message)
                self.assertNotIn('https://', message)

    def test_bounded_stderr_capture(self):
        code, stderr = server.run_downloader([sys.executable, '-c', 'import sys; sys.stderr.write("x" * 100000)'])
        self.assertEqual(code, 0)
        self.assertEqual(len(stderr), server.STDERR_LIMIT)

    def test_produce_checks_output_and_timeout(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch('server.run_downloader', return_value=(0, '')):
                with self.assertRaises(server.DownloadError): server.produce('x','mp4','best',d)
                p=Path(d)/'My title.mp4'; p.write_bytes(b'ok')
                self.assertEqual(server.produce('x','mp4','best',d), p)
                with mock.patch('server.MAX_BYTES', 1):
                    with self.assertRaises(server.DownloadError): server.produce('x','mp4','best',d)
            with mock.patch('server.run_downloader', side_effect=subprocess.TimeoutExpired('yt-dlp',1)):
                with self.assertRaises(server.DownloadError): server.produce('x','mp4','best',d)

class DiagnosticCooldownTests(unittest.TestCase):
    def setUp(self):
        with server.COOLDOWN_LOCK:
            server.COOLDOWNS.clear()
    def tearDown(self):
        with server.COOLDOWN_LOCK:
            server.COOLDOWNS.clear()

    def test_explicit_statuses_and_generic_warnings(self):
        for text in ('HTTP Error 429: Too Many Requests', 'HTTP status 429',
                     'HTTP status code: 429', 'response 429', 'response status code: 429',
                     'ERROR: [youtube] Too Many Requests'):
            with self.subTest(text=text):
                self.assertEqual(server.classify_diagnostic(text)[0], 'rate_limit')
        for text in ('WARNING: rate limit settings may apply',
                     'WARNING: too many requests may be possible',
                     'ERROR: requested format not available; WARNING: rate limit',
                     '429 views', 'ERROR: error code 4290', 'rate limit'):
            with self.subTest(text=text):
                self.assertNotEqual(server.classify_diagnostic(text)[0], 'rate_limit')
        self.assertEqual(server.classify_diagnostic('WARNING: rate limit\nERROR: Requested format is not available')[0], 'format_unavailable')

    def test_logging_opt_in_fixed_labels_only(self):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stderr(output):
            server.log_diagnostic('rate_limit')
        self.assertEqual(output.getvalue(), '')
        with mock.patch.dict(os.environ, {'DIAGNOSTICS':'1'}, clear=True), contextlib.redirect_stderr(output):
            server.log_diagnostic('rate_limit')
            server.log_diagnostic('https://private.example/id /tmp/secret')
        self.assertEqual(output.getvalue(), 'rate_limit\nunknown\n')

    def test_cooldown_monotonic_and_platform_isolation(self):
        with mock.patch('server.time.monotonic', return_value=100.0):
            self.assertEqual(server.start_cooldown('youtube'), 300)
            self.assertEqual(server.cooldown_remaining('youtube'), 300)
            self.assertEqual(server.cooldown_remaining('tiktok'), 0)
        with mock.patch('server.time.monotonic', return_value=399.1):
            self.assertEqual(server.cooldown_remaining('youtube'), 1)
        with mock.patch('server.time.monotonic', return_value=400.0):
            self.assertEqual(server.cooldown_remaining('youtube'), 0)
            self.assertNotIn('youtube', server.COOLDOWNS)

    def test_concurrent_cooldown_updates(self):
        barrier = threading.Barrier(20)
        results = []
        def worker():
            barrier.wait()
            results.append(server.start_cooldown('youtube'))
        threads = [threading.Thread(target=worker) for _ in range(20)]
        with mock.patch('server.time.monotonic', return_value=100):
            for thread in threads: thread.start()
            for thread in threads: thread.join(2)
        self.assertEqual(results, [300] * 20)
        self.assertEqual(server.COOLDOWNS, {'youtube':400})

class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        cls.thread=threading.Thread(target=cls.httpd.serve_forever,daemon=True); cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.httpd.server_close(); cls.thread.join()
    def setUp(self):
        with server.COOLDOWN_LOCK:
            server.COOLDOWNS.clear()
    def tearDown(self):
        with server.COOLDOWN_LOCK:
            server.COOLDOWNS.clear()
    def request(self, method, path, body=None):
        c=http.client.HTTPConnection('127.0.0.1',self.httpd.server_port,timeout=5)
        c.request(method,path,body=body,headers={'Content-Type':'application/json'})
        r=c.getresponse(); result=(r.status,dict(r.getheaders()),r.read()); c.close(); return result
    def test_routes_and_bad_request(self):
        self.assertEqual(self.request('GET','/unknown')[0],404)
        self.assertEqual(self.request('POST','/unknown','{}')[0],404)
        self.assertEqual(self.request('POST','/api/download','bad')[0],400)
    def test_success_and_cleanup(self):
        seen=[]
        def produce(url,fmt,quality,d):
            seen.append(Path(d)); p=Path(d)/'A good title.mp4'; p.write_bytes(b'content'); return p
        with mock.patch('server.produce',side_effect=produce):
            status, headers, data=self.request('POST','/api/download',json.dumps({'url':f'https://youtu.be/{ID}','format':'mp4'}))
        self.assertEqual(status,200); self.assertEqual(data,b'content')
        self.assertIn('A good title.mp4',headers['Content-Disposition'])
        deadline = time.monotonic() + 2
        while seen[0].exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(seen[0].exists())
    def test_failure_cleans_up(self):
        seen=[]
        def fail(url,fmt,quality,d):
            seen.append(Path(d)); (Path(d)/'partial').write_bytes(b'x'); raise server.DownloadError('failed')
        with mock.patch('server.produce',side_effect=fail):
            self.assertEqual(self.request('POST','/api/download',json.dumps({'url':f'https://youtu.be/{ID}','format':'mp4'}))[0],502)
        deadline = time.monotonic() + 2
        while seen[0].exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertFalse(seen[0].exists())
    def test_shorts_api_reports_sanitized_diagnostic(self):
        with mock.patch('server.run_downloader', return_value=(1, 'ERROR https://secret.example /tmp/secret: Requested format is not available')):
            status, _, body = self.request('POST', '/api/download', json.dumps({'url': f'https://youtube.com/shorts/{ID}', 'format': 'mp4', 'quality': '1080'}))
        self.assertEqual(status, 502)
        message = json.loads(body)['error']
        self.assertIn('quality', message)
        self.assertNotIn('secret', message)

    def test_busy(self):
        with mock.patch('server.SLOTS') as slots:
            slots.acquire.return_value=False
            self.assertEqual(self.request('POST','/api/download',json.dumps({'url':f'https://youtu.be/{ID}','format':'mp4'}))[0],503)

    def test_rate_limit_cooldown_and_isolation_no_leak(self):
        output = io.StringIO()
        body = json.dumps({'url':f'https://youtu.be/{ID}', 'format':'mp4'})
        other = json.dumps({'url':'https://instagram.com/p/ABC/', 'format':'mp4'})
        with mock.patch.dict(os.environ, {'DIAGNOSTICS':'1'}, clear=True), contextlib.redirect_stderr(output), \
             mock.patch('server.run_downloader', return_value=(1, 'ERROR: HTTP Error 429: https://secret.example/ID /tmp/private')) as run:
            status, headers, response = self.request('POST', '/api/download', body)
            self.assertEqual(status, 429)
            self.assertTrue(1 <= int(headers['Retry-After']) <= 300)
            self.assertNotIn(b'secret', response)
            status, headers, response = self.request('POST', '/api/download', body)
            self.assertEqual(status, 429)
            self.assertEqual(run.call_count, 1)
            self.assertTrue(1 <= int(headers['Retry-After']) <= 300)
            self.request('POST', '/api/download', other)
            self.assertEqual(run.call_count, 2)
        self.assertEqual(output.getvalue().splitlines(), ['rate_limit'] * 3)

    def test_warning_does_not_trigger_cooldown_or_leak(self):
        output = io.StringIO()
        with mock.patch.dict(os.environ, {'DIAGNOSTICS':'1'}, clear=True), contextlib.redirect_stderr(output), \
             mock.patch('server.run_downloader', return_value=(1, 'WARNING rate limit https://secret/id /tmp/secret\nERROR: Requested format is not available')) as run:
            body = json.dumps({'url':f'https://youtu.be/{ID}', 'format':'mp4'})
            for _ in range(2):
                status, headers, response = self.request('POST', '/api/download', body)
                self.assertEqual(status, 502)
                self.assertNotIn('Retry-After', headers)
                self.assertNotIn(b'secret', response)
            self.assertEqual(run.call_count, 2)
        self.assertEqual(output.getvalue().splitlines(), ['format_unavailable'] * 2)

    def test_parallel_requests_during_cooldown_never_call_downloader(self):
        server.start_cooldown('youtube')
        barrier = threading.Barrier(10)
        results = []
        def worker():
            barrier.wait()
            body = json.dumps({'url':f'https://youtu.be/{ID}', 'format':'mp4'})
            results.append(self.request('POST', '/api/download', body)[0])
        threads = [threading.Thread(target=worker) for _ in range(10)]
        with mock.patch('server.run_downloader') as run:
            for thread in threads: thread.start()
            for thread in threads: thread.join(7)
            run.assert_not_called()
        self.assertEqual(sorted(results), [429] * 10)

if __name__ == '__main__': unittest.main()

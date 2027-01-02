import http.client
import threading
import unittest
from http.server import ThreadingHTTPServer
import server

class ConfigTests(unittest.TestCase):
    def test_defaults_and_invalid_local(self):
        self.assertEqual(server.configuration({}), ('127.0.0.1', 8000, None))
        for env in ({'HOST':'0.0.0.0'}, {'PORT':'0'}, {'PORT':'65536'}, {'PORT':'-1'}):
            with self.subTest(env=env), self.assertRaises(ValueError): server.configuration(env)
    def test_render(self):
        self.assertEqual(server.configuration({'RENDER':'true','PORT':'10000','RENDER_EXTERNAL_HOSTNAME':'My-App.OnRender.Com'}), ('0.0.0.0',10000,'my-app.onrender.com'))
        for hostname in ('', 'https://foo.com', 'foo.com:443', 'foo..com', 'foo.com.', '*.example.com', 'evil.com@foo.com', '127.0.0.1', 'x.localhost', '-foo.com', 'x.internal'):
            with self.subTest(hostname=hostname), self.assertRaises(ValueError): server.configuration({'RENDER':'true','PUBLIC_HOSTNAME':hostname})

class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.http=ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls): cls.http.shutdown();cls.http.server_close();cls.thread.join()
    def request(self,method,path,headers=None,body=None):
        c=http.client.HTTPConnection('127.0.0.1',self.http.server_port,timeout=5);c.request(method,path,body=body,headers=headers or {});r=c.getresponse();data=r.read();code=r.status;c.close();return code,data
    def test_get_and_absent_api(self):
        for path in ('/','/index.html','/?x=1'):
            status,data=self.request('GET',path);self.assertEqual(status,200);self.assertEqual(data,(server.ROOT/'index.html').read_bytes())
        self.assertEqual(self.request('GET','/missing')[0],404)
        self.assertEqual(self.request('GET','/api/download')[0],404)
        self.assertEqual(self.request('POST','/api/download',body='{}')[0],404)
    def test_local_security(self):
        host=f'localhost:{self.http.server_port}'
        self.assertEqual(self.request('GET','/',{'Host':host,'Origin':'http://'+host})[0],200)
        for headers in ({'Host':'evil.example'}, {'Host':host,'Origin':'https://'+host}, {'Host':host,'Origin':'http://evil.example'}):
            with self.subTest(headers=headers):self.assertEqual(self.request('GET','/',headers)[0],403)
        self.assertEqual(self.request('GET','/',{'Host':host,'Sec-Fetch-Site':'cross-site'})[0],200)
        self.assertEqual(self.request('POST','/api/download',{'Host':host,'Sec-Fetch-Site':'cross-site'},'{}')[0],403)
    def test_duplicate_headers(self):
        c=http.client.HTTPConnection('127.0.0.1',self.http.server_port);c.putrequest('GET','/',skip_host=True);c.putheader('Host',f'localhost:{self.http.server_port}');c.putheader('Host','evil.example');c.endheaders();r=c.getresponse();self.assertEqual(r.status,403);r.read();c.close()

class RenderTests(ServerTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass();cls.http.public_host='my-app.onrender.com'
    def test_get_and_absent_api(self):
        h={'Host':'my-app.onrender.com'}
        self.assertEqual(self.request('GET','/',h)[0],200)
        self.assertEqual(self.request('POST','/api/download',h,'{}')[0],404)
        self.assertEqual(self.request('GET','/missing',h)[0],404)
    def test_local_security(self):
        for headers in ({'Host':'evil.example','X-Forwarded-Host':'my-app.onrender.com'},{'Host':'my-app.onrender.com','Origin':'https://evil.example'},{'Host':'my-app.onrender.com','Origin':'http://my-app.onrender.com'},{'Host':'my-app.onrender.com:10000'}):
            with self.subTest(headers=headers):self.assertEqual(self.request('GET','/',headers)[0],403)
        self.assertEqual(self.request('GET','/',{'Host':'MY-APP.ONRENDER.COM:443','Origin':'https://my-app.onrender.com'})[0],200)
        self.assertEqual(self.request('POST','/api/download',{'Host':'my-app.onrender.com','Sec-Fetch-Site':'cross-site'},'{}')[0],403)

if __name__=='__main__':unittest.main()

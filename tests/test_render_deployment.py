"""HTTP deployment contracts; no live map, LLM or email calls."""
import http.client
from contextlib import closing
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from src.web_app import WebApplication
from web_server import ExclusiveHTTPServer, handler_for


class RenderDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            'RENDER': 'true', 'RENDER_EXTERNAL_HOSTNAME': 'tracemate.onrender.com',
            'TRACEMATE_PUBLIC_HOST': '', 'TRACEMATE_PUBLIC_HOST_FILE': '',
            'DEEPSEEK_API_KEY': '', 'AMAP_WEB_SERVICE_KEY': '', 'AMAP_API_KEY': '',
        })
        self.env.start()
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / 'accounts.sqlite3'
        self.start_server()

    def start_server(self):
        self.app = WebApplication(db_path=self.db)
        self.server = ExclusiveHTTPServer(('127.0.0.1', 0), handler_for(self.app))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.app.database.conn.close()

    def tearDown(self):
        self.stop_server()
        self.temp.cleanup()
        self.env.stop()

    def request(self, path, host='tracemate.onrender.com', method='GET', body=None, **headers):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        conn.request(method, path, body, {'Host': host, **headers})
        response = conn.getresponse()
        result = response.status, {k.title():v for k,v in response.getheaders()}, response.read()
        conn.close()
        return result

    def test_health_does_not_create_guest_and_reads_database(self):
        status, headers, body = self.request('/healthz')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {'status': 'ok'})
        self.assertNotIn('Set-Cookie', headers)
        self.assertEqual(self.app.database.conn.execute('SELECT count(*) FROM people').fetchone()[0], 0)
        self.app.database.conn.close()
        self.assertEqual(self.request('/healthz')[0], 500)

    def test_hosts_cookies_private_files_and_origin(self):
        self.assertEqual(self.request('/')[0], 200)
        self.assertEqual(self.request('/', host='attacker.example')[0], 403)
        for path in ['/image-review/', '/data/private/tracemate.sqlite3', '/render.yaml']:
            self.assertEqual(self.request(path)[0], 404)
        status, headers, _ = self.request('/api/bootstrap')
        self.assertEqual(status, 200)
        self.assertIn('; Secure', headers['Set-Cookie'])
        self.assertIn('HttpOnly', headers['Set-Cookie'])
        self.assertEqual(self.request('/api/account/profile', method='POST', body='{}',
            Origin='https://attacker.example', **{'Content-Type': 'application/json'})[0], 403)
        with patch.dict(os.environ, TRACEMATE_PUBLIC_HOST='walk.example.com'):
            self.assertEqual(self.request('/healthz', host='walk.example.com')[0], 200)
            self.assertEqual(self.request('/healthz')[0], 200)
            self.assertIn('; Secure', self.request('/api/bootstrap', host='walk.example.com')[1]['Set-Cookie'])
        local = f'localhost:{self.server.server_port}'
        self.assertNotIn('; Secure', self.request('/api/bootstrap', host=local)[1]['Set-Cookie'])

    def test_guest_survives_restart_and_backup(self):
        _, headers, _ = self.request('/api/bootstrap')
        cookie = headers['Set-Cookie'].split(';')[0]
        profile = json.dumps({'nickname': 'Render guest', 'signature': 'Shanghai walks', 'avatar': 'default'})
        self.assertEqual(self.request('/api/account/profile', method='POST', body=profile,
            Cookie=cookie, Origin='https://tracemate.onrender.com', **{'Content-Type': 'application/json'})[0], 200)
        self.stop_server()
        self.start_server()
        self.assertIn(b'Render guest', self.request('/api/bootstrap', Cookie=cookie)[2])
        backup = Path(self.temp.name) / 'backup.sqlite3'
        result = subprocess.run([sys.executable, 'scripts/backup_accounts.py', '--db', str(self.db),
            '--output', str(backup)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        import sqlite3
        with closing(sqlite3.connect(backup)) as conn:
            self.assertEqual(conn.execute('SELECT nickname FROM people').fetchone()[0], 'Render guest')

    def test_render_refuses_ephemeral_database(self):
        env = dict(os.environ, TRACEMATE_DB_PATH=str(self.db))
        result = subprocess.run([sys.executable, 'web_server.py'], env=env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('persistent disk', result.stderr)


if __name__ == '__main__':
    unittest.main()

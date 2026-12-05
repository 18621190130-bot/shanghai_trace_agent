"""ASGI-only contracts: bounded bodies, lifecycle and unchanged catalogue."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.fastapi_app import create_app
from src.web_app import WebApplication


class FastAPIMigrationTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ, AMAP_WEB_SERVICE_KEY='', AMAP_API_KEY='',
            DEEPSEEK_API_KEY='', TRACEMATE_PUBLIC_HOST_FILE='',TRACEMATE_PUBLIC_HOST='',
            RENDER_EXTERNAL_HOSTNAME='')
        self.env.start();self.addCleanup(self.env.stop)
        self.business=WebApplication()
        self.app=create_app(self.business)
        self.client=TestClient(self.app,base_url='http://localhost:8765')

    def test_real_fastapi_routes_and_schema(self):
        self.assertIsInstance(self.app,FastAPI)
        schema=self.client.get('/openapi.json').json()
        self.assertIn('/api/generate',schema['paths'])
        self.assertIn('requestBody',schema['paths']['/api/generate']['post'])
        self.assertEqual(self.client.get('/api/bootstrap').json()['pois'],json.loads(json.dumps(self.business.catalogue)))
        self.assertEqual(len(json.loads(json.dumps(self.business.catalogue))),58)
        self.assertEqual(len(self.client.get('/api/curated').json()['walks']),6)

    def test_body_errors_keep_frontend_contract(self):
        for payload,status in [('[]',400),('{',400),('',413),('x'*32769,413)]:
            result=self.client.post('/api/generate',content=payload,headers={'Content-Type':'application/json'})
            self.assertEqual(result.status_code,status)
            self.assertEqual(result.json(),{'error':'invalid_input'})
            self.assertIn('content-security-policy',result.headers)
        self.assertEqual(self.client.post('/api/generate',content='{}').status_code,415)

    def test_chunked_body_is_bounded_without_content_length(self):
        result=self.client.post('/api/generate',content=iter([b'{'*20000,b'x'*20000]),
            headers={'Content-Type':'application/json'})
        self.assertEqual(result.status_code,413)

    def test_host_origin_and_private_routes(self):
        self.assertEqual(self.client.get('/healthz',headers={'Host':'evil.example'}).status_code,403)
        self.assertEqual(self.client.post('/api/generate',json={},headers={'Origin':'https://evil.example'}).status_code,403)
        with patch.dict(os.environ,RENDER_EXTERNAL_HOSTNAME='walk.onrender.com'):
            for path in ['/openapi.json','/image-review/','/data/private/mail.json']:
                self.assertEqual(self.client.get(path,headers={'Host':'walk.onrender.com'}).status_code,404)

    def test_owned_database_lifecycle_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            db=Path(folder)/'accounts.sqlite3'
            app=create_app(db_path=db)
            self.assertFalse(db.exists())
            with TestClient(app,base_url='http://localhost:8765') as client:
                self.assertEqual(client.get('/healthz').status_code,200)
                client.get('/api/bootstrap')
                cookie=client.cookies.get('tm_session')
                self.assertEqual(client.post('/api/account/profile',json={
                    'nickname':'Persistent guest','avatar':'default','signature':'Walking Shanghai'}).status_code,200)
            with TestClient(create_app(db_path=db),base_url='http://localhost:8765') as client:
                result=client.get('/api/bootstrap',headers={'Cookie':f'tm_session={cookie}'})
                self.assertIn('Persistent guest',result.text)
                self.assertEqual(client.get('/healthz').json(),{'status':'ok'})


if __name__=='__main__':unittest.main()

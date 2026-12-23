"""Mock-provider verification only; no network or API key needed."""
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import Agent, glm_provider
from db import Database
from services import Lab, RuleError
from server import make_server

def response(message):
    return io.BytesIO(json.dumps({'choices':[{'message':message}]}).encode())

def tool(name,args,id):
    return {'role':'assistant','content':None,'tool_calls':[{'id':id,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}

class GLMUpgradeTests(unittest.TestCase):
    def setUp(self):
        for p in (patch('agent._glm_wait'), patch('agent._glm_last_finished',None)):
            p.start();self.addCleanup(p.stop)
    def test_api_contract_international(self):
        with patch.dict(os.environ, {'GLM_API_KEY':'fake-test-key','GLM_REGION':'international'}), patch('agent.urllib.request.urlopen', return_value=response({'role':'assistant','content':'OK'})) as opener:
            result=glm_provider([{'role':'user','content':'test'}],[])
            request=opener.call_args.args[0]
            self.assertEqual(request.full_url,'https://api.z.ai/api/paas/v4/chat/completions')
            self.assertEqual(json.loads(request.data)['model'],'glm-4.7-flash')
            self.assertEqual(result['content'],'OK')

    def test_api_contract_china(self):
        with patch.dict(os.environ, {'GLM_API_KEY':'fake-test-key','GLM_REGION':'china'}), patch('agent.urllib.request.urlopen', return_value=response({'role':'assistant','content':'OK'})) as opener:
            glm_provider([{'role':'user','content':'test'}],[])
            self.assertEqual(opener.call_args.args[0].full_url,'https://open.bigmodel.cn/api/paas/v4/chat/completions')

    def test_missing_key_and_http_error(self):
        with patch.dict(os.environ, {'GLM_API_KEY':''}):
            with self.assertRaisesRegex(RuleError,'not configured'): glm_provider([],[])
        err=urllib.error.HTTPError('https://api.z.ai',429,'Limit',{},None)
        with patch.dict(os.environ, {'GLM_API_KEY':'fake-test-key','GLM_REGION':'international'}), patch('agent.urllib.request.urlopen', side_effect=err):
            with self.assertRaisesRegex(RuleError,'HTTP 429'): glm_provider([],[])

    def test_glm_proposal_and_local_confirmation(self):
        with tempfile.TemporaryDirectory() as tmp:
            lab=Lab(Database(Path(tmp)/'demo.db'),now=lambda:datetime(2026,12,23,9))
            messages=[tool('search_equipment',{'query':'flume A'},'a'),tool('check_availability',{'code':'HL-01','start':'2026-12-24 10:00','end':'2026-12-24 12:00'},'b'),tool('propose_booking',{'code':'HL-01','start':'2026-12-24 10:00','end':'2026-12-24 12:00'},'c'),{'role':'assistant','content':'Proposed slot.'}]
            with patch.dict(os.environ, {'GLM_API_KEY':'fake-test-key','GLM_REGION':'international'}), patch('agent.urllib.request.urlopen', side_effect=[response(m) for m in messages]):
                agent=Agent(lab)
                r=agent.run('glmtest','Researcher A','Book flume A tomorrow 10:00–12:00','glm')
                self.assertEqual([x['tool'] for x in r['trace']],['search_equipment','check_availability','propose_booking'])
                self.assertEqual(len(lab.reservations()),0)
                self.assertEqual(r['options'][0]['code'],'HL-01')
                done=agent.run('glmtest','Researcher A','option 1','glm')
                self.assertEqual(done['trace'][0]['tool'],'confirm_booking')
                self.assertEqual(len(lab.reservations()),1)

    def test_config_exposes_only_boolean(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'GLM_API_KEY':'fake-test-key'}):
            server=make_server(Lab(Database(Path(tmp)/'demo.db')),0)
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/api/config',timeout=5) as resp:
                    obj=json.load(resp)['data']
                self.assertIs(obj['glm_configured'],True)
                self.assertNotIn('fake-test-key',json.dumps(obj))
            finally:
                server.shutdown();server.server_close();t.join()

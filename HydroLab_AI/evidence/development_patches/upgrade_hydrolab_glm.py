#!/usr/bin/env python3
"""Add Z.ai GLM-4.7-Flash to the original HydroLab AI without changing the database.
Run from the HydroLab_AI project folder: python /path/to/upgrade_hydrolab_glm.py
"""
from pathlib import Path
from datetime import datetime
import argparse
import shutil
import sys

GLM_PROVIDER = '''def glm_provider(messages, tools):
    """Use a standard GLM API key; no secret is returned by the browser API."""
    key = os.environ.get('GLM_API_KEY')
    if not key:
        raise RuleError('GLM API key not configured. Set GLM_API_KEY, restart the server, or use Offline mode.')
    region = os.environ.get('GLM_REGION', 'international').lower()
    urls = {
        'international': 'https://api.z.ai/api/paas/v4/chat/completions',
        'china': 'https://open.bigmodel.cn/api/paas/v4/chat/completions',
    }
    if region not in urls:
        raise RuleError('GLM_REGION must be international or china.')
    # Fixed model: do not fall back silently to paid models.
    data = {'model': 'glm-4.7-flash', 'messages': messages, 'tools': tools,
            'stream': False, 'thinking': {'type': 'disabled'}, 'max_tokens': 1024}
    req = urllib.request.Request(urls[region], json.dumps(data).encode(),
        {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            message = json.load(resp)['choices'][0]['message']
        if not isinstance(message, dict):
            raise ValueError('Unexpected response')
        return message
    except urllib.error.HTTPError as error:
        hints = {400: 'Check the request format and model availability.',
                 401: 'Check the key and GLM_REGION.',
                 402: 'Check free-model access and account balance.',
                 403: 'Check account permission and region.',
                 429: 'Rate limit or quota reached; retry later.'}
        raise RuleError(f'GLM API HTTP {error.code}. {hints.get(error.code, "Check your account and retry.")} No reservation was made.') from None
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        raise RuleError('GLM API connection or response failed. Check your network and API access. No reservation was made.') from None

'''

TEST_CODE = '''"""Mock-provider verification only; no network or API key needed."""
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
'''

NOTES = '''# GLM upgrade for HydroLab AI

This version adds a third planner, GLM-4.7-Flash, to the original offline and DeepSeek options. Existing SQLite data and business rules are preserved. The GLM provider uses a fixed model, a standard API key and a region-specific HTTPS endpoint. It does not expose the API key to the browser or allow the model to commit bookings. A local confirmation still inserts reservations after revalidation.

## Run (Ubuntu WSL)

Stop server.py with Ctrl+C. From the project folder run:

```bash
read -rsp "Enter new GLM API key: " GLM_API_KEY; echo
export GLM_API_KEY
export GLM_REGION=international
python server.py
```

Use `export GLM_REGION=china` only if you created the key on bigmodel.cn; the international key from z.ai uses `international`. Never save the key in screenshots, source code, Git or the report. The API key is temporary for this terminal. Refresh the browser, choose GLM-4.7-Flash, and ask about simulated maintenance or book flume A tomorrow at 10:00–12:00. Review and explicitly confirm an option only if desired.

Run `python -m unittest discover -s tests -v` to test 39 cases. The new GLM tests use mocked responses and real local functions/storage. They do not prove live API access. You must personally run the live demonstration and record actual screenshots and tool traces. If the provider gives a rate limit or access error, retain the evidence and use Offline mode to demonstrate the core system. Check the provider's current model entitlement and rates before using it.

Add your actual GLM screenshots, prompts, outcomes and this design change to the original editable assignment report. Do not claim a live request succeeded until it does. Update the report's limitations and tool list to reflect your own run.

Official documentation: https://docs.z.ai/guides/overview/quick-start and https://docs.bigmodel.cn/cn/guide/models/free/glm-4.7-flash.
'''

def replace_once(text, old, new, name):
    if text.count(old) != 1:
        raise ValueError(f'{name}: expected original source pattern was not found exactly once; no files changed.')
    return text.replace(old,new,1)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,default=Path.cwd())
    args=parser.parse_args();root=args.project.resolve()
    names=['agent.py','server.py','static/index.html','static/app.js']
    if not all((root/n).is_file() for n in names):
        raise SystemExit('Open the HydroLab_AI folder containing agent.py and server.py, then run again.')
    original={n:(root/n).read_text(encoding='utf-8') for n in names}
    if 'def glm_provider(' in original['agent.py']:
        if all(marker in original[n] for n,marker in [('server.py','glm_configured'),('static/index.html','value="glm"'),('static/app.js','glm_configured')]):
            print('GLM upgrade already installed. No files changed.');return
        raise SystemExit('Partial GLM upgrade detected. Restore original files before retrying.')
    updated=dict(original)
    pairs={
      'agent.py':[
        ('+ optional DeepSeek tool-calling planner.', '+ optional DeepSeek and GLM tool-calling planners.'),
        ('\nclass Agent:\n', '\n'+GLM_PROVIDER+'class Agent:\n'),
        ('def __init__(self,lab,live_provider=provider):','def __init__(self,lab,live_provider=provider,glm_live_provider=glm_provider):'),
        ('self.lab=lab;self.live_provider=live_provider;self.sessions={}', 'self.lab=lab;self.live_provider=live_provider;self.glm_live_provider=glm_live_provider;self.sessions={}'),
        ("if mode not in ('offline','deepseek'):","if mode not in ('offline','deepseek','glm'):"),
        ("if mode=='deepseek':\n                        reply=self._live(query,state,call)", "if mode in ('deepseek','glm'):\n                        reply=self._live(query,state,call,mode)"),
        ('def _live(self,query,state,call):','def _live(self,query,state,call,mode=\'deepseek\'):'),
        ('m=self.live_provider(messages,tools)', "m=(self.glm_live_provider if mode=='glm' else self.live_provider)(messages,tools)"),
        ("messages.append({k:m[k] for k in ('role','content','tool_calls','reasoning_content') if k in m})", "messages.append({k:m[k] for k in ('role','content','tool_calls','reasoning_content') if k in m and (mode!='glm' or k!='reasoning_content')})"),
      ],
      'server.py':[("'deepseek_configured':bool(os.environ.get('DEEPSEEK_API_KEY'))", "'deepseek_configured':bool(os.environ.get('DEEPSEEK_API_KEY')),'glm_configured':bool(os.environ.get('GLM_API_KEY'))")],
      'static/index.html':[('<option value="deepseek">DeepSeek model</option>', '<option value="deepseek">DeepSeek model</option><option value="glm">GLM-4.7-Flash</option>')],
      'static/app.js':[
        ("$('mode').value==='deepseek'?'Live mode sends your fictional question and tool results to the configured DeepSeek API. No real personal or lab data.':'Offline planner calls local Python tools; no API key required.'", "$('mode').value!=='offline'?'Live mode sends your fictional question and tool results to the selected '+($('mode').value==='glm'?'Z.ai GLM':'DeepSeek')+' API. No real personal or lab data.':'Offline planner calls local Python tools; no API key required.'"),
        ("if(!c.deepseek_configured)$('mode').querySelector('[value=deepseek]').textContent='DeepSeek model (key not set)'", "if(!c.deepseek_configured)$('mode').querySelector('[value=deepseek]').textContent='DeepSeek model (key not set)';if(!c.glm_configured)$('mode').querySelector('[value=glm]').textContent='GLM-4.7-Flash (key not set)'"),
      ]
    }
    try:
        for name, changes in pairs.items():
            for old,new in changes: updated[name]=replace_once(updated[name],old,new,name)
        for n in ('agent.py','server.py'):compile(updated[n],n,'exec')
        compile(TEST_CODE,'tests/test_glm_upgrade.py','exec')
    except (ValueError,SyntaxError) as e:
        raise SystemExit(str(e))
    newfiles={'tests/test_glm_upgrade.py':TEST_CODE,'GLM_UPGRADE.md':NOTES}
    if any((root/n).exists() for n in newfiles):
        raise SystemExit('An upgrade notes or test file already exists; no files changed.')
    backup=root/('glm_upgrade_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    for n in names:
        target=backup/n;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/n,target)
    try:
        for n,contents in {**updated,**newfiles}.items():
            path=root/n;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(contents,encoding='utf-8')
    except OSError:
        for n in names:shutil.copy2(backup/n,root/n)
        for n in newfiles:(root/n).unlink(missing_ok=True)
        raise
    print('SUCCESS: GLM-4.7-Flash integration installed.')
    print('Original files backed up to:',backup.name)
    print('Your existing database, equipment, and reservations were not modified.')
    print('Next: read GLM_UPGRADE.md, set GLM_API_KEY, and restart server.py.')

if __name__=='__main__':main()

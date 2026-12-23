#!/usr/bin/env python3
"""Install bounded GLM 429 retry/pacing for the existing HydroLab_AI upgrade."""
from pathlib import Path
from datetime import datetime
import argparse, shutil

PROVIDER = '''# Stagger calls to the free API; never switch to a paid model or another account.
import time as _glm_time
_glm_wait = _glm_time.sleep
_glm_last_finished = None
_glm_gate = threading.Lock()

def glm_provider(messages, tools):
    global _glm_last_finished
    key = os.environ.get('GLM_API_KEY')
    if not key:
        raise RuleError('GLM API key not configured. Set GLM_API_KEY and restart.')
    region = os.environ.get('GLM_REGION', 'international').lower()
    urls = {'international':'https://api.z.ai/api/paas/v4/chat/completions',
            'china':'https://open.bigmodel.cn/api/paas/v4/chat/completions'}
    if region not in urls:
        raise RuleError('GLM_REGION must be international or china.')
    data = {'model':'glm-4.7-flash','messages':messages,'tools':tools,
            'stream':False,'thinking':{'type':'disabled'},'max_tokens':1024}
    req = urllib.request.Request(urls[region],json.dumps(data).encode(),
        {'Authorization':'Bearer '+key,'Content-Type':'application/json','User-Agent':'HydroLab-AI/1.2'})
    with _glm_gate:
        for attempt in range(3):
            # Keep at least 8 seconds between completion and the next request.
            if _glm_last_finished is not None:
                pause = 8 - (_glm_time.monotonic() - _glm_last_finished)
                if pause > 0: _glm_wait(pause)
            try:
                with urllib.request.urlopen(req,timeout=60) as resp:
                    message=json.load(resp)['choices'][0]['message']
                if not isinstance(message,dict): raise ValueError('Unexpected response')
                return message
            except urllib.error.HTTPError as error:
                # Log only numeric provider code, never the raw response or API key.
                code=''
                try:
                    parsed=json.loads(error.read()).get('error',{})
                    raw=str(parsed.get('code',''))
                    if raw.isdigit() and len(raw)<=8:code=raw
                except (OSError,ValueError,TypeError,AttributeError): pass
                detail=f' (provider code {code})' if code else ''
                hints={400:'Check request format.',401:'Check key and region.',402:'Check free-model entitlement and balance.',403:'Check account permission.',429:'Rate limit, quota or provider capacity reached.'}
                # Retry only temporary 429s, not billing or policy restrictions.
                # Respect numeric Retry-After; if server requests a longer wait, stop.
                wait=(15,30)[attempt] if attempt<2 else 0
                retry_after=(error.headers or {}).get('Retry-After','')
                if retry_after:
                    try: wait=max(wait,float(retry_after))
                    except (ValueError,TypeError):wait=0
                if error.code==429 and attempt<2 and code not in ('1113','1313') and 0<wait<=90:
                    print(f'GLM rate limited{detail}; retrying in {wait:g} seconds.',flush=True)
                    _glm_wait(wait)
                    continue
                raise RuleError(f'GLM API HTTP {error.code}{detail}. {hints.get(error.code,"Check your account and retry later.")} No reservation was made.') from None
            except (OSError,ValueError,KeyError,IndexError,TypeError):
                raise RuleError('GLM API connection or response failed. Check network and API access. No reservation was made.') from None
            finally:
                _glm_last_finished=_glm_time.monotonic()

'''

TEST = '''"""Deterministic tests for bounded GLM pacing, retry, and safe error reporting."""
import io,json,os,sys,unittest,urllib.error
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import agent
from services import RuleError

def ok():return io.BytesIO(json.dumps({'choices':[{'message':{'role':'assistant','content':'OK'}}]}).encode())
def err(code='1302',status=429,headers=None):
    return urllib.error.HTTPError('https://api.z.ai',status,'test',headers or {},io.BytesIO(json.dumps({'error':{'code':code}}).encode()))
class GLMRetryTests(unittest.TestCase):
    def setUp(self):
        for p in (patch.dict(os.environ,{'GLM_API_KEY':'fake-key','GLM_REGION':'international'}),patch.object(agent,'_glm_wait'),patch.object(agent,'_glm_last_finished',None)):
            p.start();self.addCleanup(p.stop)
    def test_temporary_429_then_success(self):
        with patch('agent.urllib.request.urlopen',side_effect=[err(),ok()]) as call:
            self.assertEqual(agent.glm_provider([],[])['content'],'OK')
            self.assertEqual(call.call_count,2)
            agent._glm_wait.assert_any_call(15)
    def test_honor_retry_after(self):
        with patch('agent.urllib.request.urlopen',side_effect=[err(headers={'Retry-After':'45'}),ok()]):
            agent.glm_provider([],[]);agent._glm_wait.assert_any_call(45)
    def test_retry_limit(self):
        with patch('agent.urllib.request.urlopen',side_effect=[err(),err(),err()]) as call:
            with self.assertRaisesRegex(RuleError,'HTTP 429.*1302'):agent.glm_provider([],[])
            self.assertEqual(call.call_count,3)
    def test_billing_no_retry(self):
        with patch('agent.urllib.request.urlopen',side_effect=err('1113')) as call:
            with self.assertRaisesRegex(RuleError,'1113'):agent.glm_provider([],[])
            self.assertEqual(call.call_count,1)
    def test_long_retry_after_no_immediate_retry(self):
        with patch('agent.urllib.request.urlopen',side_effect=err(headers={'Retry-After':'120'})) as call:
            with self.assertRaisesRegex(RuleError,'HTTP 429'):agent.glm_provider([],[])
            self.assertEqual(call.call_count,1)
'''


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',type=Path,default=Path.cwd());a=p.parse_args();root=a.project.resolve()
    names=['agent.py','static/app.js','tests/test_glm_upgrade.py']
    if not all((root/n).is_file() for n in names):raise SystemExit('Run this inside the HydroLab_AI folder after installing the GLM upgrade.')
    orig={n:(root/n).read_text(encoding='utf-8') for n in names}
    if '_glm_gate = threading.Lock()' in orig['agent.py']:
        print('GLM retry fix is already installed. No files changed.');return
    source=orig['agent.py']
    if source.count('def glm_provider(messages, tools):')!=1 or source.count('\nclass Agent:')!=1:raise SystemExit('Original GLM upgrade source not recognized. No files changed.')
    begin=source.index('def glm_provider(messages, tools):');end=source.index('\nclass Agent:',begin)
    if 'GLM_API_KEY' not in source[begin:end] or 'glm-4.7-flash' not in source[begin:end]:raise SystemExit('Original GLM provider not recognized.')
    new=dict(orig, **{'agent.py':source[:begin]+PROVIDER+source[end:]})
    # Previous mock tests should not incur wall-clock delays after this upgrade.
    old='class GLMUpgradeTests(unittest.TestCase):\n'
    if new['tests/test_glm_upgrade.py'].count(old)!=1:raise SystemExit('Original upgrade test suite changed; no files modified.')
    new['tests/test_glm_upgrade.py']=new['tests/test_glm_upgrade.py'].replace(old,old+"    def setUp(self):\n        for p in (patch('agent._glm_wait'), patch('agent._glm_last_finished',None)):\n            p.start();self.addCleanup(p.stop)\n")
    # Avoid an unnecessary blank screen while the provider waits or retries.
    old="const sess=session;const mode=$('mode').value;bubble(query,'user');"
    if new['static/app.js'].count(old)!=1:raise SystemExit('Original browser script changed; no files modified.')
    new['static/app.js']=new['static/app.js'].replace(old,old+"if(mode==='glm')$('trace').textContent='Waiting for GLM. Rate-limited requests may be retried; please wait.';")
    add='tests/test_glm_rate_limit.py'
    if (root/add).exists():raise SystemExit('Rate limit test already exists; no files changed.')
    compile(new['agent.py'],'agent.py','exec');compile(new['tests/test_glm_upgrade.py'],'tests/test_glm_upgrade.py','exec');compile(TEST,add,'exec')
    backup=root/('glm_retry_backup_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    for n in names:
        dest=backup/n;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/n,dest)
    try:
        for n,v in new.items():(root/n).write_text(v,encoding='utf-8')
        (root/add).write_text(TEST,encoding='utf-8')
    except OSError:
        for n in names:shutil.copy2(backup/n,root/n)
        (root/add).unlink(missing_ok=True);raise
    print('SUCCESS: GLM rate limit handling installed.')
    print('Source backups:',backup.name)
    print('Database unchanged. Restart server.py and wait for each GLM request.')
    print('Maximum two automatic retries per request; no paid-model fallback.')

if __name__=='__main__':main()

"""Deterministic tests for bounded GLM pacing, retry, and safe error reporting."""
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

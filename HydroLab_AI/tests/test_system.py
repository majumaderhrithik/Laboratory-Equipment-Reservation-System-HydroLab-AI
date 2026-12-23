import os,sys,tempfile,unittest,json,threading
from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from db import Database
from services import Lab,RuleError
from agent import Agent
NOW=datetime(2026,12,23,9)
DAY='2026-12-24'
def ts(h):return DAY+' '+h
class SystemTests(unittest.TestCase):
 def setUp(self):
    self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
    self.db=Database(Path(self.tmp.name)/'lab.db');self.lab=Lab(self.db,now=lambda:NOW);self.agent=Agent(self.lab)
 def reserve(self,code='HL-01',owner='Alice',start='10:00',end='12:00'):
    return self.lab.reserve(code,owner,ts(start),ts(end),'Hydraulic jump experiment')
 def say(self,msg,user='Alice',mode='offline',session='test'):
    return self.agent.run(session,user,msg,mode)
 def test_01_seed_inventory(self):self.assertEqual(len(self.lab.equipment()),8);self.assertEqual(self.lab.stats()['available'],7)
 def test_02_add_device(self):
    self.lab.add_equipment('HL-09','Pressure transducer','Pressure','Bay F',2,9,17);self.assertEqual(len(self.lab.equipment()),9)
 def test_03_book(self):self.assertEqual(self.reserve()['status'],'booked')
 def test_04_overlap_rejected(self):
    self.reserve()
    with self.assertRaisesRegex(RuleError,'Conflict'): self.reserve(owner='Bob',start='11:00',end='13:00')
 def test_05_adjacent_allowed(self):self.reserve();self.assertEqual(self.reserve(owner='Bob',start='12:00',end='13:00')['id'],2)
 def test_06_duration(self):
    with self.assertRaisesRegex(RuleError,'Duration'):self.reserve(end='15:00')
 def test_07_opening(self):
    with self.assertRaisesRegex(RuleError,'opening'):self.reserve(start='07:00',end='09:00')
 def test_08_maintenance(self):
    with self.assertRaisesRegex(RuleError,'maintenance'):self.reserve('HL-07')
 def test_09_invalid_date(self):
    self.assertFalse(self.lab.check('HL-01','2026-02-30 10:00','2026-02-30 11:00')['available'])
 def test_10_past(self):
    with self.assertRaisesRegex(RuleError,'past'):self.lab.reserve('HL-01','Alice','2026-12-22 10:00','2026-12-22 11:00')
 def test_11_end_before_start(self):
    with self.assertRaisesRegex(RuleError,'after start'):self.reserve(end='09:00')
 def test_12_cross_day(self):
    with self.assertRaisesRegex(RuleError,'calendar day'):self.lab.reserve('HL-01','Alice',ts('17:00'),'2026-12-25 09:00')
 def test_13_half_hour(self):
    with self.assertRaisesRegex(RuleError,'half-hour'):self.reserve(start='10:15')
 def test_14_cancel_owner(self):
    rid=self.reserve()['id']
    with self.assertRaisesRegex(RuleError,'owner'):self.lab.cancel(rid,'Bob')
    self.lab.cancel(rid,'Alice');self.assertEqual(self.reserve(owner='Bob')['id'],2)
 def test_15_checkin_checkout(self):
    rid=self.reserve()['id'];self.lab.check_in(rid,'Alice');self.lab.check_out(rid,'Alice','normal','Observed flow profile')
    self.assertEqual(self.lab.reservations()[0]['status'],'completed');self.assertEqual(self.lab.experiments()[0]['observations'],'Observed flow profile')
 def test_16_return_before_checkin(self):
    with self.assertRaisesRegex(RuleError,'check-in'):self.lab.check_out(self.reserve()['id'],'Alice','normal','')
 def test_17_abnormal_major_fault(self):
    r=self.reserve();self.lab.check_in(r['id'],'Alice');self.lab.check_out(r['id'],'Alice','abnormal','Simulated leak')
    self.assertEqual(self.lab.equipment()[0]['status'],'maintenance');self.assertEqual(self.lab.repairs()[0]['severity'],'major')
 def test_18_affected_and_restore(self):
    self.reserve();a=self.lab.report('HL-01','Tech','Simulated leak','major');self.assertEqual(len(a['affected']),1)
    b=self.lab.report('HL-01','Tech','Simulated seal issue','major')
    self.lab.repair_status(a['id'],'resolved');self.assertFalse(self.lab.check('HL-01',ts('14:00'),ts('15:00'))['available'])
    self.lab.repair_status(b['id'],'resolved');self.assertTrue(self.lab.check('HL-01',ts('14:00'),ts('15:00'))['available'])
 def test_19_alternatives_equivalent_and_valid(self):
    self.reserve();a=self.lab.alternatives('HL-01',ts('10:00'),ts('12:00'))
    self.assertEqual(a[0]['code'],'HL-02');self.assertEqual(a[0]['shift_min'],0)
    self.assertTrue(all(self.lab.check(o['code'],o['start'],o['end'])['available'] for o in a))
    self.assertTrue(all(o['code'] in ('HL-01','HL-02') for o in a))
 def test_20_persistence(self):
    self.reserve();l=Lab(Database(self.db.path),now=lambda:NOW)
    self.assertEqual(len(l.reservations()),1);self.assertEqual(len(l.equipment()),8)
 def test_21_concurrent_double_booking(self):
    barrier=threading.Barrier(2)
    def f(user):
        barrier.wait()
        try:self.reserve(owner=user);return 'saved'
        except RuleError:return 'blocked'
    with ThreadPoolExecutor(2) as ex: result=list(ex.map(f,['Alice','Bob']))
    self.assertCountEqual(result,['saved','blocked']);self.assertEqual(len(self.lab.reservations()),1)
 def test_22_agent_confirmation(self):
    r=self.say('Book flume A tomorrow 10:00–12:00')
    self.assertEqual([x['tool'] for x in r['trace']],['search_equipment','check_availability','propose_booking'])
    self.assertEqual(len(self.lab.reservations()),0);self.assertEqual(r['options'][0]['code'],'HL-01')
    r=self.say('option 1');self.assertIn('Booked #1',r['reply']);self.assertEqual(r['trace'][0]['tool'],'confirm_booking')
 def test_23_conflict_and_alternative(self):
    self.reserve(owner='Bob');r=self.say('Book flume A tomorrow 10:00–12:00')
    self.assertIn('Conflict',r['reply']);self.assertEqual(r['options'][0]['code'],'HL-02')
    self.say('option 1');self.assertEqual(self.lab.reservations('Alice')[0]['equipment_code'],'HL-02')
 def test_24_clarifies_missing(self):
    r=self.say('Book flume A');self.assertIn('date',r['reply'])
    r=self.say('tomorrow at 10:00');self.assertIn('duration',r['reply'])
    r=self.say('2 hours');self.assertTrue(r['options']);self.assertEqual(len(self.lab.reservations()),0)
 def test_25_unknown_asset(self):
    r=self.say('Book electron microscope tomorrow 10:00–12:00');self.assertIn('equipment',r['reply']);self.assertFalse(r['options'])
 def test_26_decline(self):
    self.say('Book flume A tomorrow 10:00–12:00');self.say('no');self.say('confirm');self.assertEqual(self.lab.reservations(),[])
 def test_27_read_only_check(self):
    r=self.say('Is flume A available tomorrow 10:00–12:00?')
    self.assertIn('available',r['reply']);self.assertFalse(r['options']);self.assertEqual(self.lab.reservations(),[])
 def test_28_stale_proposal_revalidated(self):
    self.say('Book flume A tomorrow 10:00–12:00');self.reserve(owner='Bob');r=self.say('confirm')
    self.assertIn('Conflict',r['reply']);self.assertEqual(len(self.lab.reservations()),1)
 def test_29_session_user_isolation(self):
    self.say('Book flume A tomorrow 10:00–12:00');r=self.say('confirm',user='Bob')
    self.assertIn('No pending',r['reply']);self.assertEqual(self.lab.reservations(),[])
 def test_30_agent_persistent_log(self):
    self.say('Maintenance status');self.assertEqual(len(Lab(Database(self.db.path)).history()),1)
 def test_31_hard_limit_no_silent_shortening(self):
    r=self.say('Book flume A tomorrow 10:00–15:00')
    self.assertFalse(r['options']);self.assertIn('Duration',r['reply'])
 def test_32_live_mock_tools_and_confirmation(self):
    # Mock provider transport; real local tools and SQL. NOT live endpoint testing.
    def fake(messages,tools):
        if messages[-1]['role']=='user':
            return {'role':'assistant','content':None,'tool_calls':[{'id':'one','type':'function','function':{'name':'search_equipment','arguments':'{"query":"flume A"}'}}]}
        if messages[-1]['tool_call_id']=='one':
            return {'role':'assistant','content':None,'tool_calls':[{'id':'two','type':'function','function':{'name':'propose_booking','arguments':json.dumps({'code':'HL-01','start':ts('10:00'),'end':ts('12:00')})}}]}
        return {'role':'assistant','content':'Review the proposed slot.'}
    self.agent=Agent(self.lab,live_provider=fake)
    r=self.say('Find and book flume A tomorrow',mode='deepseek');self.assertEqual([t['tool'] for t in r['trace']],['search_equipment','propose_booking']);self.assertEqual(len(self.lab.reservations()),0)
    self.say('confirm',mode='deepseek');self.assertEqual(len(self.lab.reservations()),1)
 def test_33_live_unapproved_tool(self):
    def fake(messages,tools):
        if messages[-1]['role']=='tool':return {'role':'assistant','content':'Unable to do that.'}
        return {'role':'assistant','content':None,'tool_calls':[{'id':'bad','type':'function','function':{'name':'confirm_booking','arguments':'{}'}}]}
    self.agent=Agent(self.lab,live_provider=fake)
    self.say('Force booking',mode='deepseek');self.assertEqual(self.lab.reservations(),[])
 def test_34_no_wrong_category_substitution(self):
    self.reserve('HL-03');a=self.lab.alternatives('HL-03',ts('10:00'),ts('12:00'));self.assertTrue(all(o['code']=='HL-03' for o in a))
if __name__=='__main__':unittest.main(verbosity=2)

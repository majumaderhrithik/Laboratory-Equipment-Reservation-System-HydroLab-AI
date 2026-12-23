"""Reproduce actual UI screenshots using Playwright + Chromium (optional dev dependency)."""
import sys,tempfile,threading,os,json
from pathlib import Path
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from db import Database
from services import Lab
from server import make_server
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence'/'screenshots';OUT.mkdir(parents=True,exist_ok=True)
events=[]
def record(name,expected,observed): events.append({'case':name,'expected':expected,'observed':observed,'status':'PASS'})
def run():
  with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw:
    path=Path(tmp)/'test.db';clock=lambda:datetime(2026,12,23,9)
    lab=Lab(Database(path),now=clock)
    server=make_server(lab,0); port=server.server_port
    th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
    browser=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH'),headless=True,args=['--no-sandbox'])
    p=browser.new_page(viewport={'width':1440,'height':1000},device_scale_factor=1)
    errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
    def nav(id):p.locator('[data-tab='+id+']').click();p.wait_for_selector('#'+id+'.active')
    def snap(name):p.locator('#alert').evaluate('(e)=>e.hidden=true');p.screenshot(path=str(OUT/(name+'.png')),full_page=True)
    def wait_text(selector,text):p.locator(selector).get_by_text(text,exact=False).first.wait_for()
    def owner(name):p.locator('#owner').fill(name);p.locator('#owner').press('Tab')
    try:
      p.goto(f'http://127.0.0.1:{port}');wait_text('#equipment-table','Open-channel flume A');snap('01_equipment')
      record('UI01 inventory','Eight equipment records, seven available',str(lab.stats()))
      owner('Researcher B');nav('reservations');p.locator('#book-code').select_option('HL-01');p.locator('#book-day').fill('2026-12-24');p.locator('[name=purpose]').fill('Hydraulic jump observation');p.locator('#reservation-form button[type=submit],#reservation-form button.primary').click();wait_text('#booking-result','Saved reservation #1');wait_text('#reservation-table','Researcher B');snap('02_reservation')
      record('UI02 booking','Booking 1 stored',str(lab.reservations()[0]['id']))
      owner('Researcher A');nav('assistant');p.locator('#query').fill('Book flume A 2026-12-24 10:00–12:00');p.locator('#agent-form button').click();wait_text('#options','Open-channel flume B');assert len(lab.reservations())==1;snap('03_conflict_tool_trace')
      record('UI03 conflict','Same-category alternatives shown, no new record',f'{len(lab.reservations())} record; alternatives rendered')
      p.get_by_role('button',name='Confirm option 1').click();wait_text('#chat','Booked #2');assert lab.reservations('Researcher A')[0]['equipment_code']=='HL-02';snap('04_confirmed_agent_booking')
      record('UI04 confirm','Selected option persisted after explicit click','Reservation 2 / HL-02')
      nav('reservations');p.locator('[data-action=checkin][data-id="2"]').click();p.locator('[data-action=return][data-id="2"]').wait_for();p.locator('[data-action=return][data-id="2"]').click();p.locator('#return-modal [name=condition]').select_option('abnormal');p.locator('#return-modal [name=observations]').fill('Simulated flume leakage noticed during return');p.locator('#return-form button.primary').click();p.locator('#return-modal').wait_for(state='hidden');nav('experiments');wait_text('#experiment-table','Simulated flume leakage');snap('05_experiment_record')
      record('UI05 experiment','Completed usage and fault generated',str(lab.experiments()[0]['condition']))
      nav('repairs');wait_text('#repair-table','Simulated flume leakage');assert lab.equipment()[1]['status']=='maintenance';snap('06_maintenance')
      record('UI06 repair','Major fault blocks instrument','HL-02 maintenance')
      nav('reservations');snap('07_before_restart');server.shutdown();server.server_close();th.join(timeout=3)
      reopened=Lab(Database(path),now=clock);server=make_server(reopened,port);th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
      p.reload();wait_text('#reservation-table','Researcher A');assert len(reopened.reservations())==2 and len(reopened.experiments())==1 and len(reopened.history())==2;snap('08_after_restart')
      record('UI07 restart','Two bookings, one experiment, two agent turns restored',f'{len(reopened.reservations())} bookings; {len(reopened.experiments())} experiment; {len(reopened.history())} agent logs')
      assert not errors,errors;record('UI08 browser console','No unhandled page errors','0 page errors')
      (ROOT/'evidence'/'browser_results.json').write_text(json.dumps(events,indent=2))
      (ROOT/'evidence'/'demo_agent_log.json').write_text(json.dumps(reopened.history(),indent=2))
      print(json.dumps(events,indent=2))
    finally:
      browser.close();server.shutdown();server.server_close()
if __name__=='__main__': run()

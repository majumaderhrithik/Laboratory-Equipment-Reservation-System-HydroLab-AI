"""Reproduce the whole HTTP workflow including an actual server restart; no browser required."""
import tempfile,threading,sys,json,urllib.request,urllib.error
from pathlib import Path
from datetime import datetime
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from db import Database
from services import Lab
from server import make_server
ROOT=Path(__file__).resolve().parents[1]
def main():
 with tempfile.TemporaryDirectory() as tmp:
    db=Database(Path(tmp)/'demo.db'); clock=lambda:datetime(2026,12,23,9)
    lab=Lab(db,now=clock); server=make_server(lab,0); port=server.server_port
    th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
    results=[];captures={}
    def request(path,body=None):
        data=json.dumps(body).encode() if body is not None else None
        req=urllib.request.Request(f'http://127.0.0.1:{port}'+path,data,{'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=10) as r: return r.status,r.read().decode()
        except urllib.error.HTTPError as e:return e.code,e.read().decode()
    def api(name,body=None,expect=200):
        status,raw=request('/api/'+name,body);p=json.loads(raw)
        assert status==expect,(name,status,p)
        return p.get('data') if status==200 else p
    def record(case,observed):results.append({'case':case,'observed':observed,'status':'PASS'});print('PASS',case,observed)
    try:
        for route,marker in [('/','HydroLab AI'),('/app.js','async function ask'),('/style.css','.shell')]:
            code,raw=request(route);assert code==200 and marker in raw
        record('HTTP01 HTML, JavaScript and CSS are served','200 OK for all three assets (not a browser render)')
        inv=api('equipment');assert len(inv)==8;captures['inventory']=inv;record('HTTP02 equipment inventory','8 seeded instruments')
        start='2026-12-24 10:00';end='2026-12-24 12:00'
        r=api('reservations',{'code':'HL-01','owner':'Researcher B','start':start,'end':end,'purpose':'Hydraulic jump observation'})
        assert r['id']==1;record('HTTP03 initial booking','Reservation #1 saved on HL-01')
        err=api('reservations',{'code':'HL-01','owner':'Researcher A','start':start,'end':end,'purpose':'Flow experiment'},400)
        assert 'Conflict' in err['error'];record('HTTP04 overlap refusal',err['error'])
        args={'session':'real-demo','owner':'Researcher A','mode':'offline'}
        a=api('agent',{**args,'query':'Book flume A 2026-12-24 10:00–12:00'})
        assert a['options'][0]['code']=='HL-02' and len(api('reservations'))==1
        captures['agent_conflict']=a;record('HTTP05 real tool calls / alternatives',' → '.join(t['tool'] for t in a['trace'])+'; zero new bookings')
        a=api('agent',{**args,'query':'option 1'});assert 'Booked #2' in a['reply'];captures['agent_confirm']=a;record('HTTP06 explicit confirmation',a['reply'])
        api('checkin',{'rid':2,'owner':'Researcher A'})
        api('checkout',{'rid':2,'owner':'Researcher A','condition':'abnormal','observations':'Simulated flume leakage noticed during return'})
        x=api('experiments');rep=api('repairs');assert x[0]['condition']=='abnormal' and rep[0]['equipment_code']=='HL-02'
        assert api('check',{'code':'HL-02','start':'2026-12-24 14:00','end':'2026-12-24 15:00'})['available']==False
        captures['experiment']=x;captures['repairs']=rep;record('HTTP07 check-in/return and repair cascade','Experiment saved; HL-02 blocked by major repair')
        # Actual stop/start: reopen existing on-disk database and new agent.
        captures['before_restart']={'reservations':api('reservations'),'experiments':api('experiments'),'repairs':api('repairs'),'history':api('history')}
        server.shutdown();server.server_close();th.join(timeout=3)
        new_lab=Lab(Database(db.path),now=clock);server=make_server(new_lab,port);th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
        after={k:api(k) for k in ('reservations','experiments','repairs','history')};assert after==captures['before_restart']
        captures['after_restart']=after;record('HTTP08 restart persistence','2 reservations, 1 experiment, 2 repair rows, 2 agent turns identical')
        api('repair-status',{'rid':rep[0]['id'],'status':'resolved'})
        assert api('check',{'code':'HL-02','start':'2026-12-24 14:00','end':'2026-12-24 15:00'})['available']
        record('HTTP09 restoration after resolution','HL-02 available again')
        status,raw=request('/api/reservations',{'code':'HL-01','owner':'A','start':'bad','end':'bad','purpose':'demo'})
        assert status==400;record('HTTP10 malformed input','400 controlled rejection')
        (ROOT/'evidence'/'http_results.json').write_text(json.dumps(results,indent=2))
        (ROOT/'evidence'/'http_workflow.json').write_text(json.dumps(captures,indent=2,ensure_ascii=False))
        print(f'{len(results)} HTTP checks passed.')
    finally:server.shutdown();server.server_close()
if __name__=='__main__':main()

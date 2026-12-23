"""Transactional lab business rules shared by the UI and both assistant planners."""
from datetime import datetime,timedelta
import json,re
from db import Database
FMT='%Y-%m-%d %H:%M'
def fmt(t): return t.strftime(FMT)
class RuleError(ValueError): pass
def parse(s):
    try:
        if not isinstance(s,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2} \d{2}:\d{2}',s): raise ValueError()
        return datetime.strptime(s,FMT)
    except ValueError: raise RuleError('Use YYYY-MM-DD HH:MM (24-hour lab-local time).')
def clean(s,label,limit=250):
    if not isinstance(s,str) or not s.strip() or len(s)>limit: raise RuleError(f'{label} is required (max {limit} characters).')
    return s.strip()
def rows(c,sql,args=()): return [dict(r) for r in c.execute(sql,args)]
def one(c,sql,args=()):
    r=c.execute(sql,args).fetchone()
    return dict(r) if r else None

class Lab:
    def __init__(self,db=None,now=None):
        self.db=db or Database(); self.db.init(); self.now=now or datetime.now
    def equipment(self):
        with self.db.connect() as c: return rows(c,'SELECT * FROM equipment ORDER BY code')
    def _asset(self,c,code):
        e=one(c,'SELECT * FROM equipment WHERE code=?',(code,))
        if not e: raise RuleError('Unknown equipment ID.')
        return e
    def add_equipment(self,code,name,category,location,max_hours,open_hour,close_hour):
        code=clean(code,'Asset code',12).upper()
        if not re.fullmatch(r'HL-[A-Z0-9]{2,8}',code): raise RuleError('Use HL- followed by 2–8 letters or digits.')
        name=clean(name,'Name');category=clean(category,'Category');location=clean(location,'Location')
        try: max_hours,open_hour,close_hour=map(int,(max_hours,open_hour,close_hour))
        except (ValueError,TypeError): raise RuleError('Hours must be integers.')
        if not(1<=max_hours<=12 and 0<=open_hour<close_hour<=23): raise RuleError('Invalid duration or opening hours.')
        with self.db.connect(True) as c:
            if one(c,'SELECT code FROM equipment WHERE code=?',(code,)): raise RuleError('Asset code already exists.')
            c.execute('INSERT INTO equipment VALUES(?,?,?,?,?,?,?,?,?)',(code,name,category,location,max_hours,open_hour,close_hour,'[]','available'))
        return code
    def _validate(self,c,code,start,end):
        e=self._asset(c,code); a,b=parse(start),parse(end)
        if b<=a: raise RuleError('End must be after start.')
        if a<self.now().replace(second=0,microsecond=0): raise RuleError('Start time is in the past.')
        if a.date()!=b.date(): raise RuleError('Booking must remain in one calendar day.')
        if a.minute%30 or b.minute%30: raise RuleError('Use half-hour boundaries (:00 or :30).')
        if (b-a)>timedelta(hours=e['max_hours']): raise RuleError(f"Duration exceeds {e['max_hours']} h limit.")
        if a.hour<e['open_hour'] or b.hour+b.minute/60>e['close_hour']: raise RuleError('Outside equipment opening hours.')
        if e['status']!='available': raise RuleError(f"Equipment is {e['status']}.")
        overlap=one(c,"SELECT id FROM reservations WHERE equipment_code=? AND status IN ('booked','in_use') AND start<? AND end>?",(code,end,start))
        if overlap: raise RuleError(f"Conflict with reservation #{overlap['id']}.")
        return e
    def check(self,code,start,end):
        with self.db.connect() as c:
            try: self._validate(c,code,start,end); return {'available':True,'reason':'Slot is available'}
            except RuleError as ex: return {'available':False,'reason':str(ex)}
    def reserve(self,code,owner,start,end,purpose='Hydraulic experiment'):
        owner=clean(owner,'Demo user',80); purpose=clean(purpose,'Experiment purpose')
        # BEGIN IMMEDIATE serializes validation and insert, preventing a double booking.
        with self.db.connect(True) as c:
            self._validate(c,code,start,end)
            rid=c.execute('INSERT INTO reservations(equipment_code,owner,purpose,start,end,created_at) VALUES(?,?,?,?,?,?)',(code,owner,purpose,start,end,fmt(self.now()))).lastrowid
            return {'id':rid,'equipment_code':code,'owner':owner,'start':start,'end':end,'status':'booked'}
    def reservations(self,owner=None):
        sql='SELECT r.*,e.name FROM reservations r JOIN equipment e ON e.code=r.equipment_code'
        with self.db.connect() as c:
            return rows(c,sql+(' WHERE lower(owner)=lower(?)' if owner else '')+' ORDER BY start,id',(owner,) if owner else ())
    def _reservation(self,c,rid,owner):
        r=one(c,'SELECT * FROM reservations WHERE id=?',(rid,))
        if not r: raise RuleError('Reservation not found.')
        if not isinstance(owner,str) or r['owner'].casefold()!=owner.strip().casefold(): raise RuleError('Only the reservation owner may do that in this demo.')
        return r
    def cancel(self,rid,owner):
        with self.db.connect(True) as c:
            r=self._reservation(c,rid,owner)
            if r['status']!='booked': raise RuleError('Only a booked reservation can be cancelled.')
            c.execute("UPDATE reservations SET status='cancelled' WHERE id=?",(rid,))
    def check_in(self,rid,owner):
        with self.db.connect(True) as c:
            r=self._reservation(c,rid,owner)
            if r['status']!='booked': raise RuleError('Check-in requires a booked reservation.')
            if self._asset(c,r['equipment_code'])['status']!='available': raise RuleError('Equipment is not available.')
            if one(c,"SELECT id FROM reservations WHERE equipment_code=? AND status='in_use'",(r['equipment_code'],)): raise RuleError('Equipment is already checked in.')
            # Classroom simulation: lifecycle actions are permitted outside the scheduled time.
            c.execute("UPDATE reservations SET status='in_use' WHERE id=?",(rid,))
            c.execute('INSERT INTO experiments(reservation_id,check_in) VALUES(?,?)',(rid,fmt(self.now())))
    def check_out(self,rid,owner,condition,observations):
        if condition not in ('normal','abnormal'): raise RuleError('Select normal or abnormal condition.')
        if not isinstance(observations,str) or len(observations)>1000: raise RuleError('Notes must be <= 1000 characters.')
        if condition=='abnormal' and not observations.strip(): raise RuleError('Describe the abnormal condition.')
        with self.db.connect(True) as c:
            r=self._reservation(c,rid,owner)
            if r['status']!='in_use': raise RuleError('Check-out requires check-in.')
            c.execute("UPDATE reservations SET status='completed' WHERE id=?",(rid,))
            c.execute('UPDATE experiments SET check_out=?,condition=?,observations=? WHERE reservation_id=?',(fmt(self.now()),condition,observations,rid))
            if condition=='abnormal':
                self._report(c,r['equipment_code'],r['owner'],observations,'major')
    def experiments(self):
        with self.db.connect() as c: return rows(c,'SELECT x.*,r.equipment_code,r.owner,r.purpose,e.name FROM experiments x JOIN reservations r ON r.id=x.reservation_id JOIN equipment e ON e.code=r.equipment_code ORDER BY x.id DESC')
    def _report(self,c,code,reporter,description,severity):
        self._asset(c,code)
        rid=c.execute('INSERT INTO repairs(equipment_code,reporter,description,severity,created_at) VALUES(?,?,?,?,?)',(code,reporter,description,severity,fmt(self.now()))).lastrowid
        if severity=='major': c.execute("UPDATE equipment SET status='maintenance' WHERE code=? AND status<>'retired'",(code,))
        affected=rows(c,"SELECT id,start,end FROM reservations WHERE equipment_code=? AND status='booked' AND end>? ORDER BY start",(code,fmt(self.now()))) if severity=='major' else []
        return {'id':rid,'affected':affected}
    def report(self,code,reporter,description,severity):
        reporter=clean(reporter,'Reporter',80);description=clean(description,'Description',1000)
        if severity not in ('minor','major'): raise RuleError('Severity is minor or major.')
        with self.db.connect(True) as c: return self._report(c,code,reporter,description,severity)
    def repair_status(self,rid,status):
        if status not in ('in_progress','resolved'): raise RuleError('Invalid repair status.')
        with self.db.connect(True) as c:
            r=one(c,'SELECT * FROM repairs WHERE id=?',(rid,))
            if not r or r['status']=='resolved': raise RuleError('No open repair with that ID.')
            c.execute('UPDATE repairs SET status=?,resolved_at=? WHERE id=?',(status,fmt(self.now()) if status=='resolved' else None,rid))
            if status=='resolved' and r['severity']=='major' and not one(c,"SELECT id FROM repairs WHERE equipment_code=? AND severity='major' AND status<>'resolved'",(r['equipment_code'],)):
                c.execute("UPDATE equipment SET status='available' WHERE code=? AND status='maintenance'",(r['equipment_code'],))
    def repairs(self):
        with self.db.connect() as c: return rows(c,'SELECT r.*,e.name FROM repairs r JOIN equipment e ON e.code=r.equipment_code ORDER BY r.id DESC')
    def alternatives(self,code,start,end):
        a,b=parse(start),parse(end);duration=b-a
        if duration<=timedelta(0) or a.date()!=b.date() or duration>timedelta(hours=12): return []
        with self.db.connect() as c:
            asset=self._asset(c,code)
            candidates=rows(c,"SELECT * FROM equipment WHERE category=? AND status='available' ORDER BY code",(asset['category'],))
            pool=[]
            for e in candidates:
                t=a.replace(hour=e['open_hour'],minute=0);last=a.replace(hour=e['close_hour'],minute=0)
                free=[]
                while t+duration<=last:
                    try:
                        self._validate(c,e['code'],fmt(t),fmt(t+duration))
                        free.append({'code':e['code'],'name':e['name'],'start':fmt(t),'end':fmt(t+duration),'shift_min':int(abs((t-a).total_seconds())/60)})
                    except RuleError: pass
                    t+=timedelta(minutes=30)
                for side in ([f for f in free if f['start']==start],[f for f in free if f['start']<start],[f for f in free if f['start']>start]):
                    if side: pool.append(min(side,key=lambda x:x['shift_min']))
            pool.sort(key=lambda x:(x['shift_min'],x['code']!=code,x['start'],x['code']))
            return pool[:4]
    def stats(self):
        with self.db.connect() as c:
            return {'equipment':c.execute('SELECT count(*) FROM equipment').fetchone()[0],
                    'available':c.execute("SELECT count(*) FROM equipment WHERE status='available'").fetchone()[0],
                    'bookings':c.execute("SELECT count(*) FROM reservations WHERE status IN ('booked','in_use')").fetchone()[0],
                    'repairs':c.execute("SELECT count(*) FROM repairs WHERE status<>'resolved'").fetchone()[0]}
    def log(self,session,mode,query,trace,reply):
        with self.db.connect(True) as c:
            c.execute('INSERT INTO agent_log(created_at,session,mode,input,trace,reply) VALUES(?,?,?,?,?,?)',(fmt(self.now()),session,mode,query,json.dumps(trace),reply))
    def history(self):
        with self.db.connect() as c: return rows(c,'SELECT * FROM agent_log ORDER BY id DESC LIMIT 50')

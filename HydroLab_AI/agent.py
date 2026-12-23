"""Bounded local workflow agent + optional DeepSeek and GLM tool-calling planners."""
import re,json,os,urllib.request,urllib.error,threading
from datetime import timedelta,datetime
from services import RuleError,parse,clean
def norm(t): return re.sub(r'[^a-z0-9]+',' ',t.lower()).strip()
ROLE = """You are HydroLab AI, a simulated university hydraulic laboratory booking assistant.
Use only listed tools and their returned facts. Ask for the missing date, 24-hour time or equipment.
Never claim a booking was made: propose_booking only creates options; the local user must explicitly
confirm an option and the server rechecks it. Do not book for other people, provide operational safety
advice, invent equipment, or ask for private data. Search inventory before proposing a booking.
Offer alternatives when a slot is blocked; do not silently change a specifically requested asset.
Keep replies short. If out of scope, explain the limits. All records are fictional demo data."""
MAX_CALLS=8
def search(lab,query):
    q=' '+norm(query)+' '; found=[]
    inventory=lab.equipment()
    for e in inventory:
        values=[e['code'],e['name'],*json.loads(e['aliases'])]
        hits=[len(norm(v)) for v in values if ' '+norm(v)+' ' in q]
        if hits: found.append((max(hits),e))
    if found:
        high=max(s for s,_ in found)
        return [{k:e[k] for k in ('code','name','category','status')} for s,e in found if s==high]
    generic=[('open channel flume','Open-channel hydraulics'),('acoustic doppler velocimeter','Point velocity measurement'),('adv','Point velocity measurement')]
    for phrase,cat in generic:
        if ' '+phrase+' ' in q:
            return [{k:e[k] for k in ('code','name','category','status')} for e in inventory if e['category']==cat]
    return []
def time_slots(msg,now):
    result={};low=msg.lower()
    d=re.search(r'\b\d{4}-\d{2}-\d{2}\b',low)
    if d:
        try: result['date']=datetime.strptime(d.group(),'%Y-%m-%d').date().isoformat()
        except ValueError: raise RuleError('Invalid calendar date.')
    elif 'tomorrow' in low: result['date']=(now+timedelta(days=1)).date().isoformat()
    elif 'today' in low: result['date']=now.date().isoformat()
    # ISO date stripped; explicit 24h HH:MM and optional 12h ranges supported.
    t=re.sub(r'\d{4}-\d{2}-\d{2}',' ',low)
    parts=list(re.finditer(r'\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b(\d{1,2}):(\d{2})\b',t))
    def hm(m):
        if m[1]:
            h=int(m[1]); minute=int(m[2] or 0)
            if not 1<=h<=12: raise RuleError('Invalid 12-hour time.')
            h=h%12+(12 if m[3]=='pm' else 0)
        else: h=int(m[4]);minute=int(m[5])
        if h>23 or minute>59: raise RuleError('Invalid time.')
        return f'{h:02d}:{minute:02d}'
    if parts: result['start']=hm(parts[0])
    if len(parts)>1: result['end']=hm(parts[1])
    du=re.search(r'\b(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b',t)
    if du:
        hours=float(du[1])
        if not 0<hours<=12 or hours*2!=int(hours*2): raise RuleError('Use a positive half-hour duration, up to 12 hours.')
        result['duration']=hours
    return result

def provider(messages,tools):
    key=os.environ.get('DEEPSEEK_API_KEY')
    if not key: raise RuleError('DeepSeek API key not configured; select Offline mode or set the environment variable.')
    url='https://api.deepseek.com/chat/completions'
    data={'model':os.environ.get('DEEPSEEK_MODEL','deepseek-v4-flash'),'messages':messages,'tools':tools,'stream':False,'thinking':{'type':'disabled'}}
    req=urllib.request.Request(url,json.dumps(data).encode(),{'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=30) as resp: return json.load(resp)['choices'][0]['message']
    except (OSError,ValueError,KeyError,IndexError) as e:
        raise RuleError('Live model request failed. Check your API access/model and network. No reservation was made.') from e

# Stagger calls to the free API; never switch to a paid model or another account.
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


class Agent:
    def __init__(self,lab,live_provider=provider,glm_live_provider=glm_provider):
        self.lab=lab;self.live_provider=live_provider;self.glm_live_provider=glm_live_provider;self.sessions={};self.lock=threading.RLock()
    def run(self,session,owner,query,mode='offline'):
        owner=clean(owner,'Demo user',80);query=clean(query,'Message',800)
        session=clean(session,'Session',80)
        if mode not in ('offline','deepseek','glm'): raise RuleError('Invalid agent mode.')
        with self.lock:
            if len(self.sessions)>200: self.sessions.clear()
            state=self.sessions.setdefault((session,owner.casefold(),mode),{'slots':{},'options':[],'history':[]})
            trace=[]
            def call(name,**args):
                if len(trace)>=MAX_CALLS: raise RuleError('Tool-call limit reached. Start a new request.')
                functions={'search_equipment':lambda query:search(self.lab,query),
                  'check_availability':self.lab.check,'find_alternatives':self.lab.alternatives,
                  'list_my_reservations':lambda:self.lab.reservations(owner),
                  'list_maintenance':self.lab.repairs,
                  'propose_booking':proposal,
                  'confirm_booking':lambda code,start,end,purpose:self.lab.reserve(code,owner,start,end,purpose)}
                if name not in functions: raise RuleError('Tool not allowed.')
                try: result=functions[name](**args)
                except (RuleError,TypeError,ValueError) as ex:
                    trace.append({'tool':name,'args':args,'result':{'error':str(ex)},'ok':False});raise RuleError(str(ex))
                trace.append({'tool':name,'args':args,'result':result,'ok':True})
                return result
            def proposal(code,start,end,purpose='Hydraulic experiment'):
                # Proposal never writes to the reservation table; confirmation is separate.
                r=self.lab.check(code,start,end)
                if r['available']:
                    e=next((x for x in self.lab.equipment() if x['code']==code),None)
                    options=[{'code':code,'name':e['name'],'start':start,'end':end,'shift_min':0}]
                else: options=self.lab.alternatives(code,start,end)
                state['options']=[dict(o,purpose=clean(purpose,'Purpose')) for o in options]
                return {'available':r['available'],'reason':r['reason'],'options':state['options']}
            try:
                low=query.strip().lower()
                if low in ('no','cancel','discard','reset','start over'):
                    state.update(slots={},options=[],history=[]);reply='Request discarded. No new reservation was made.'
                elif re.fullmatch(r'(?:confirm|option\s+[1-4]|[1-4])',low):
                    if not state['options']: reply='No pending proposal. Request a booking first.'
                    else:
                        number=int(re.search(r'\d+',low).group()) if re.search(r'\d+',low) else (1 if len(state['options'])==1 else 0)
                        if not 1<=number<=len(state['options']): reply='Choose one of the displayed option numbers.'
                        else:
                            o=state['options'][number-1];state.update(options=[],slots={})
                            r=call('confirm_booking',code=o['code'],start=o['start'],end=o['end'],purpose=o['purpose'])
                            reply=f"Booked #{r['id']} — {o['name']}, {o['start']} to {o['end'][11:]}. Saved to SQLite."
                else:
                    # Any new request invalidates earlier pending options.
                    state['options']=[]
                    if mode in ('deepseek','glm'):
                        reply=self._live(query,state,call,mode)
                    else:
                        reply=self._offline(query,state,call)
                if state['options']:
                    reply+='\n\nReview the options below. Nothing is booked until you explicitly select one.'
            except (RuleError,ValueError) as ex:
                state['options']=[];state['slots']={}
                reply=f'Unable to complete: {ex}'
            self.lab.log(session,mode,query,trace,reply)
            return {'reply':reply,'trace':trace,'options':state['options'],'mode':mode}
    def _offline(self,msg,state,call):
        low=msg.lower();sl=state['slots']
        if re.search(r'\b(my bookings|my reservations|my schedule)\b',low):
            state['slots']={};rs=call('list_my_reservations')
            return 'Your reservations:\n'+'\n'.join(f"#{r['id']} {r['name']} {r['start']}–{r['end'][11:]} ({r['status']})" for r in rs) if rs else 'No reservations for this demo user.'
        if 'maintenance' in low or 'repair status' in low:
            state['slots']={};rs=call('list_maintenance')
            return '\n'.join(f"#{r['id']} {r['name']}: {r['severity']}, {r['status']}" for r in rs) or 'No repair records.'
        intent='book' if re.search(r'\b(book|reserve|schedule|need)\b',low) else ('check' if re.search(r'\b(free|available|availability|check)\b',low) else None)
        if intent:
            sl=state['slots']={'intent':intent}
        elif not sl: return 'I can propose hydraulic equipment bookings, check availability, list your reservations or view maintenance. Example: Book flume A tomorrow 10:00–12:00.'
        matches=call('search_equipment',query=msg)
        if matches: sl['matches']=matches
        sl.update(time_slots(msg,self.lab.now()))
        missing=[x for k,x in [('matches','equipment name or ID'),('date','date (YYYY-MM-DD or tomorrow)'),('start','start time (HH:MM)')] if k not in sl]
        if not ('end' in sl or 'duration' in sl): missing.append('end time or duration')
        if missing: return 'Please specify '+', '.join(missing)+'.'
        start=sl['date']+' '+sl['start']
        end=sl['date']+' '+sl['end'] if 'end' in sl else (parse(start)+timedelta(hours=sl['duration'])).strftime('%Y-%m-%d %H:%M')
        matches=sl['matches'];intent=sl['intent'];state['slots']={}
        # Explicit asset stays explicit; a generic equipment family may try equivalent units.
        checks=[]
        for m in matches:
            r=call('check_availability',code=m['code'],start=start,end=end);checks.append((m,r))
            if r['available']:
                if intent=='check': return f"{m['name']} is available for {start}–{end[11:]}. No booking made."
                p=call('propose_booking',code=m['code'],start=start,end=end)
                return f"Proposed {m['name']} for {start}–{end[11:]}." if p['options'] else p['reason']
        m,r=checks[0]
        if intent=='check':
            opts=call('find_alternatives',code=m['code'],start=start,end=end)
            return r['reason']+' Available alternatives: '+('; '.join(f"{o['name']} {o['start']}" for o in opts) or 'none.')
        p=call('propose_booking',code=m['code'],start=start,end=end)
        return r['reason']+(' Suggested alternatives:' if p['options'] else ' No valid alternative that day.')
    def _live(self,query,state,call,mode='deepseek'):
        def spec(name,description,props,required):
            return {'type':'function','function':{'name':name,'description':description,'parameters':{'type':'object','properties':{k:{'type':'string','description':v} for k,v in props.items()},'required':required,'additionalProperties':False}}}
        slots={'code':'Exact equipment ID','start':'YYYY-MM-DD HH:MM','end':'YYYY-MM-DD HH:MM'}
        tools=[spec('search_equipment','Search inventory by name or ID',{'query':'Equipment name or code'},['query']),
          spec('check_availability','Check a slot',slots,list(slots)),
          spec('find_alternatives','Find viable equivalent instrument/time options',slots,list(slots)),
          spec('propose_booking','Save reviewed options; never commits a booking',{**slots,'purpose':'Demo experiment purpose'},list(slots)),
          spec('list_my_reservations','List current demo user reservations',{},[]),
          spec('list_maintenance','List simulated repair status',{},[])]
        allowed={t['function']['name']:set(t['function']['parameters']['properties']) for t in tools}
        hist=state['history'][-6:]
        messages=[{'role':'system','content':ROLE+' Local date/time: '+self.lab.now().strftime('%Y-%m-%d %H:%M')},*hist,{'role':'user','content':query}]
        count=0
        for _ in range(5):
            m=(self.glm_live_provider if mode=='glm' else self.live_provider)(messages,tools)
            calls=m.get('tool_calls') or []
            if not calls:
                reply=m.get('content') or 'The model returned no answer.'
                state['history']=(hist+[{'role':'user','content':query},{'role':'assistant','content':reply}])[-6:]
                return reply
            messages.append({k:m[k] for k in ('role','content','tool_calls','reasoning_content') if k in m and (mode!='glm' or k!='reasoning_content')})
            for t in calls:
                count+=1
                if count>MAX_CALLS: raise RuleError('Live agent tool limit reached.')
                name=t['function']['name']
                try:
                    args=json.loads(t['function']['arguments'])
                    if name not in allowed or not isinstance(args,dict) or not set(args)<=allowed[name] or not all(isinstance(v,str) for v in args.values()): raise RuleError('Unapproved tool or arguments.')
                    result=call(name,**args)
                except (RuleError,KeyError,ValueError,TypeError) as e: result={'error':str(e)}
                messages.append({'role':'tool','tool_call_id':t['id'],'content':json.dumps(result)})
        raise RuleError('Live agent reached its request limit.')

"""Start with python server.py. No third-party runtime packages."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlparse,parse_qs
from pathlib import Path
import json,os,argparse
from services import Lab,RuleError
from db import Database
from agent import Agent
ROOT=Path(__file__).resolve().parent
def make_server(lab,port=8000,host='127.0.0.1'):
    agent=Agent(lab)
    class Handler(BaseHTTPRequestHandler):
        def response(self,status,data,mime='application/json; charset=utf-8'):
            body=json.dumps(data,ensure_ascii=False).encode() if mime.startswith('application/json') else data
            self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers();self.wfile.write(body)
        def handle_api(self,method):
            p=urlparse(self.path); path=p.path; qs=parse_qs(p.query)
            try:
                data={}
                if method=='POST':
                    n=int(self.headers.get('Content-Length','0'))
                    if n<=0 or n>100000: raise RuleError('Invalid body length.')
                    data=json.loads(self.rfile.read(n))
                    if not isinstance(data,dict): raise RuleError('Expected JSON object.')
                gets={'/api/equipment':lab.equipment,'/api/reservations':lab.reservations,'/api/experiments':lab.experiments,'/api/repairs':lab.repairs,'/api/stats':lab.stats,'/api/history':lab.history,'/api/config':lambda:{'deepseek_configured':bool(os.environ.get('DEEPSEEK_API_KEY')),'glm_configured':bool(os.environ.get('GLM_API_KEY'))}}
                posts={'/api/equipment':lab.add_equipment,'/api/reservations':lab.reserve,'/api/check':lab.check,'/api/alternatives':lab.alternatives,'/api/cancel':lab.cancel,'/api/checkin':lab.check_in,'/api/checkout':lab.check_out,'/api/repairs':lab.report,'/api/repair-status':lab.repair_status,'/api/agent':agent.run}
                if method=='GET' and path in gets: result=gets[path]()
                elif method=='POST' and path in posts: result=posts[path](**data)
                else: self.response(404,{'ok':False,'error':'Not found'});return
                self.response(200,{'ok':True,'data':result})
            except (RuleError,TypeError,ValueError,KeyError) as e: self.response(400,{'ok':False,'error':str(e)})
            except Exception:
                self.log_error('Unexpected server error')
                self.response(500,{'ok':False,'error':'Unexpected server error. Check terminal.'})
        def do_GET(self):
            path=urlparse(self.path).path
            if path.startswith('/api/'): self.handle_api('GET');return
            assets={'/':('index.html','text/html'),'/app.js':('app.js','application/javascript'),'/style.css':('style.css','text/css')}
            if path not in assets: self.response(404,{'ok':False,'error':'Not found'});return
            filename,mime=assets[path];self.response(200,(ROOT/'static'/filename).read_bytes(),mime+'; charset=utf-8')
        def do_POST(self): self.handle_api('POST')
    return ThreadingHTTPServer((host,port),Handler)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8000);p.add_argument('--db');a=p.parse_args()
    lab=Lab(Database(a.db));server=make_server(lab,a.port)
    print(f'HydroLab AI â€” http://127.0.0.1:{server.server_port} | demo data only',flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: print('Stopped.')
    finally: server.server_close()


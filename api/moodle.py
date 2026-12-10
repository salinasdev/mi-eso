import json, urllib.request, urllib.parse, os, re
from http.server import BaseHTTPRequestHandler
from http.cookies import SimpleCookie
from cryptography.fernet import Fernet, InvalidToken
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
OPENER=urllib.request.build_opener(NoRedirect())
BASE='https://aulavirtual32.educa.madrid.org/ies.vegadeltajuna.morata/'
def post(path, data):
    req=urllib.request.Request(BASE+path, urllib.parse.urlencode(data).encode())
    with OPENER.open(req,timeout=8) as r: result=json.load(r)
    if isinstance(result,dict) and ('exception' in result or 'error' in result): raise RuntimeError(str(result.get('errorcode','moodle_error'))[:80])
    return result
def call(token,fn,**kw): return post('webservice/rest/server.php',dict(wstoken=token,wsfunction=fn,moodlewsrestformat='json',**kw))
def sync(token):
    info=call(token,'core_webservice_get_site_info'); courses=call(token,'core_enrol_get_users_courses',userid=info['userid']); tasks=[]; items=[]; warnings=[]
    for c in courses:
        try: sections=call(token,'core_course_get_contents',courseid=c['id'])
        except Exception: warnings.append('No se pudo consultar un curso'); continue
        for s in sections:
            for m in s.get('modules',[]):
                if not m.get('uservisible',True): continue
                items.append(dict(id=m['id'],s=str(c['id']),t=m['name'],modified=m.get('timemodified',0)))
    try:
        a=call(token,'mod_assign_get_assignments',**{f'courseids[{i}]':c['id'] for i,c in enumerate(courses)}) if courses else {'courses':[]}
        for c in a['courses']:
            for t in c['assignments']:
                tasks.append(dict(id=t['cmid'],s=str(c['id']),t=t['name'],due=t.get('duedate',0),done=False,modified=t.get('timemodified',0)))
    except Exception: warnings.append('No se pudieron consultar las entregas')
    try: events=call(token,'core_calendar_get_calendar_upcoming_view').get('events',[])
    except Exception: events=[]; warnings.append('Calendario no disponible')
    return dict(courses=[dict(id=str(c['id']),name=c['fullname'],shortname=c.get('shortname','')) for c in courses],tasks=tasks,items=items,events=[dict(id=e['id'],t=e['name'],due=e.get('timestart',0),s=e.get('course',{}).get('fullname','Calendario')) for e in events],warnings=warnings)

class handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def reply(self,status,data,cookie=None):
        self.send_response(status)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        if cookie: self.send_header('Set-Cookie',cookie)
        self.end_headers(); self.wfile.write(json.dumps(data).encode())
    def do_POST(self):
        if self.headers.get('Origin') != 'https://'+self.headers.get('Host','') or self.headers.get('Content-Type')!='application/json':
            return self.reply(403,{'error':'Origen no autorizado'})
        try: cipher=Fernet(os.environ['SESSION_KEY'].encode())
        except Exception: return self.reply(503,{'error':'Configura SESSION_KEY en Vercel'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=8192: return self.reply(400,{'error':'Peticion invalida'})
            data=json.loads(self.rfile.read(size)); action=data.get('action')
            if action=='logout': return self.reply(200,{'ok':True},'mieso=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0')
            if action=='login':
                user=data.get('username',''); password=data.get('password','')
                if not isinstance(user,str) or not isinstance(password,str) or not user or not password: return self.reply(400,{'error':'Introduce usuario y contrasena'})
                token=post('login/token.php',dict(username=user,password=password,service='moodle_mobile_app'))['token']
                value=cipher.encrypt(token.encode()).decode()
                return self.reply(200,{'ok':True},f'mieso={value}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=3600')
            cookies=SimpleCookie(self.headers.get('Cookie',''))
            try: token=cipher.decrypt(cookies['mieso'].value.encode(),ttl=3600).decode()
            except (KeyError,InvalidToken): return self.reply(401,{'error':'Inicia sesion'})
            if action=='sync': return self.reply(200,sync(token))
            return self.reply(400,{'error':'Accion desconocida'})
        except RuntimeError as e:
            code=str(e); return self.reply(502,{'error':'Moodle: '+(code if re.fullmatch(r'[a-zA-Z0-9_]+',code) else 'error')})
        except urllib.error.HTTPError as e: return self.reply(502,{'error':'Moodle HTTP '+str(e.code)})
        except Exception as e: return self.reply(502,{'error':'Conexion o respuesta Moodle: '+type(e).__name__})

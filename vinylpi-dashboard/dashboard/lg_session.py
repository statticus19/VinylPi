import asyncio, html, hmac, json, os, subprocess, time, fcntl, contextlib
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
ROOT=Path(os.getenv('VINYLPI_LG_STATE_DIR', str(Path.home()/'.local/share/vinylpi')))
STATE=ROOT/'lg-session.json'
PROJECT=Path(os.getenv('VINYLPI_LG_PROJECT_DIR', '')) if os.getenv('VINYLPI_LG_PROJECT_DIR') else None
ROUTE='/lg-session'
URL=os.getenv('VINYLPI_LG_SESSION_URL', ROUTE)
def initial():
    return dict(end=0,sent=9999,retry=0,last=0,status='Set the initial timer from the display.',heartbeat=0,gen=0)

@contextlib.contextmanager
def state():
    with (ROOT/'lg-session.lock').open('a') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        s=json.loads(STATE.read_text()) if STATE.exists() else initial()
        before=s.copy()
        yield s
        if before!=s:
            tmp=STATE.with_suffix('.tmp')
            tmp.write_text(json.dumps(s))
            tmp.replace(STATE)

def due(s,now):
    hours=(s['end']-now)/3600 if s['end'] else float('inf')
    return next((v for v in (0,24,72,168,720) if hours<=v and v<s['sent'] and now>=s['retry']),None)
def stamp(s):
    if not s['end']:
        return 'Not configured'
    return datetime.fromtimestamp(s['end'],ZoneInfo(os.getenv('VINYLPI_HEALTH_TIMEZONE','UTC'))).strftime('%b %d, %Y at %I:%M %p %Z')

def launch():
    if PROJECT is None:
        return False
    device=os.getenv('VINYLPI_LG_DEVICE','').strip()
    app_id=os.getenv('VINYLPI_LG_APP_ID','').strip()
    if not device or not app_id:
        return False
    try:
        return subprocess.run([str(PROJECT/'node_modules/.bin/ares-launch'),app_id,'-p','extend=true','-d',device],cwd=PROJECT,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=25).returncode==0
    except (OSError,subprocess.TimeoutExpired):
        return False

def tick(send,run=launch):
    now=int(time.time())
    with state() as s:
        if now-s['heartbeat']>=30:s['heartbeat']=now
        job=s['status']=='Queued'
        if job and now-s['last']>30:
            s['status']='Request expired. Try again.'
            job=False
        if job:s['status']='Opening'
        if s['status']=='Opening' and now-s['last']>65:s['status']='Timed out. Check the monitor.'
        seq=s['gen']
        v=due(s,now)
        if v is not None and not job:
            s['retry']=now+3600
            end=stamp(s)
    if job:
        ok=run()
        with state() as s:
            if s['gen']==seq:
                s['status']='Check the timer on the monitor and enter the hours below.' if ok else 'Launch failed. Check power, network and Developer Mode.'
        return
    if v is not None:
        title='LG Developer Mode • '+(({720:'30 days left',168:'7 days left',72:'3 days left',24:'24 hours left'}[v]) if v else 'estimated expiry reached')
        msg='Estimated expiry '+end+'. '+('Turn on the monitor, then open the link to extend. This interrupts the screen.' if v else 'Check the monitor. If signed out, enable Developer Mode locally and re-pair.')
        if send(title,msg,URL):
            with state() as s:
                if s['gen']==seq:s['sent']=v

def serve():
    from music_bridge.discord_notify import notify
    def send(title,msg,url):
        async def deliver():
            return await asyncio.wait_for(notify('health',title,msg,url),35)
        return asyncio.run(deliver())
    while True:
        try:tick(send)
        except Exception as e:print('LG timer error',type(e).__name__,flush=True)
        time.sleep(2)

def change(s,now,action,hours,gen):
    if str(s['gen'])!=gen:return 'Page outdated. Review the current status.'
    if action=='record':
        if not hours.isascii() or not hours.isdigit() or len(hours)>4 or not 1<=int(hours)<=1000:return 'Enter 1 to 1000 whole hours.'
        s.update(end=now+int(hours)*3600,sent=9999,retry=0,status='Timer updated from the displayed hours.',gen=s['gen']+1)
    elif action=='extend':
        if now-s['heartbeat']>90:return 'Renewal service offline.'
        if now-s['last']<60:return 'Wait one minute before retrying.'
        s.update(last=now,status='Queued',gen=s['gen']+1)
    return ''

def register(app,get_session):
    if os.getenv('VINYLPI_LG_SESSION_ENABLED','false').lower() != 'true':
        return
    from fastapi import Request,Form,HTTPException
    from fastapi.responses import HTMLResponse,RedirectResponse
    marker='__Host-vinylpi-lg-return'
    class ReturnAfterLogin:
        def __init__(self,app):
            self.app=app
        async def __call__(self,scope,receive,send):
            if scope['type']=='http' and scope['method']=='GET' and scope['path']=='/':
                req=Request(scope)
                if req.cookies.get(marker)=='1' and get_session(req):
                    res=RedirectResponse(ROUTE,303,headers={'Cache-Control':'no-store'})
                    res.delete_cookie(marker,path='/',secure=True,httponly=True,samesite='lax')
                    return await res(scope,receive,send)
            await self.app(scope,receive,send)
    app.add_middleware(ReturnAfterLogin)
    @app.get(ROUTE,include_in_schema=False)
    def page(request:Request):
        session=get_session(request)
        if not session:
            response=RedirectResponse('/login',303,headers={'Cache-Control':'no-store'})
            response.set_cookie(marker,'1',max_age=600,path='/',secure=True,httponly=True,samesite='lax')
            return response
        with state() as s:
            online=time.time()-s['heartbeat']<90
            fields='<input type="hidden" name="csrf" value="'+html.escape(session['csrf'],quote=True)+'"><input type="hidden" name="gen" value="'+str(s['gen'])+'">'
            refresh='<meta http-equiv="refresh" content="4">' if s['status'] in ('Queued','Opening') and online else ''
            body=f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">{refresh}
<title>LG session | VinylPi</title><main><a href="/">VinylPi</a><h1>LG Developer Mode</h1>
<p>Estimated expiry<br><strong>{stamp(s)}</strong></p>
<p>Renewal service • {'Online' if online else 'Offline'}</p><p>{html.escape(s['status'])}</p>
<p>Turn on the LG first. Extending opens Developer Mode over whatever is on screen.</p>
<form method="post">{fields}<button name="action" value="extend" {'disabled' if not online else ''}>Extend LG session</button></form>
<h2>Verify the countdown</h2><p>Read the new time on the monitor. Enter whole hours only, dropping minutes. Opening the app alone does not reset reminders.</p>
<form method="post">{fields}<label>Hours remaining <input type="number" name="hours" min="1" max="1000" required></label>
<button name="action" value="record">Save remaining hours</button></form>
<p>Discord reminders at 30 days, 7 days, 3 days, 24 hours and estimated expiry. If expired, sign in again on the monitor.</p>
<a href="{ROUTE}">Refresh status</a></main></html>"""
            response=HTMLResponse(body,headers={'Cache-Control':'no-store','X-Frame-Options':'DENY'})
            if marker in request.cookies:
                response.delete_cookie(marker,path='/',secure=True,httponly=True,samesite='lax')
            return response
    @app.post(ROUTE,include_in_schema=False)
    def submit(request:Request,csrf:str=Form(...),action:str=Form(...),gen:str=Form(...),hours:str=Form('')):
        session=get_session(request)
        if not session or not hmac.compare_digest(session['csrf'].encode(),csrf.encode()):raise HTTPException(403)
        with state() as s:err=change(s,int(time.time()),action,hours,gen)
        if err:return HTMLResponse(html.escape(err)+' <a href="/lg-session">Back</a>',409)
        return RedirectResponse(ROUTE,303)

if __name__=='__main__':serve()
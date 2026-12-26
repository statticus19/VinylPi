#!/usr/bin/env python3
"""VinylPi critical service incident monitor. One execution per systemd timer tick.

No service restarts or privileged operations. Persistent SQLite incident/outbox
state; Music Bridge's existing Discord sender handles delivery and history.
"""
import argparse
import asyncio
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import time

from music_bridge.discord_notify import notify, NotificationError

LOG = logging.getLogger('vinylpi.health_monitor')
DB = Path(os.getenv('VINYLPI_HEALTH_DB', '/var/lib/vinylpi-health/incidents.db'))
DASHBOARD_URL = os.getenv('VINYLPI_DASHBOARD_PUBLIC_URL', '').rstrip('/') + '/notifications' if os.getenv('VINYLPI_DASHBOARD_PUBLIC_URL') else ''
UNITS = (
    'vinylpi-dashboard.service', 'music-bridge.service',
    'vinyl-learning.service', 'vinyl-orchestrator.service',
    'pi-epaper.service', 'icecast2.service',
)
FAIL_AFTER = 180
RETRY_AFTER = 180


def connect(path=DB):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA busy_timeout=15000')
    db.executescript('''
    CREATE TABLE IF NOT EXISTS units (
        name TEXT PRIMARY KEY, state TEXT NOT NULL,
        down_since REAL, incident_id INTEGER NOT NULL DEFAULT 0,
        alert_queued INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT, unit TEXT NOT NULL,
        incident_id INTEGER NOT NULL, kind TEXT NOT NULL,
        created REAL NOT NULL, delivered REAL,
        attempts INTEGER NOT NULL DEFAULT 0, next_try REAL NOT NULL DEFAULT 0,
        last_error TEXT NOT NULL DEFAULT '',
        UNIQUE(unit, incident_id, kind)
    );
    ''')
    return db


def sample_unit(unit):
    try:
        run = subprocess.run(
            ['/usr/bin/systemctl', 'is-active', unit],
            capture_output=True, text=True, timeout=8, check=False)
        return run.returncode == 0 and run.stdout.strip() == 'active'
    except (OSError, subprocess.TimeoutExpired):
        # A failed systemctl command is not proof of an outage; skip sampling.
        LOG.warning('Unable to sample %s', unit)
        return None


def update_states(db, observations, now):
    """Persist incident transitions atomically; only a sustained outage alerts."""
    with db:
        for unit, healthy in observations.items():
            if healthy is None:
                continue
            old = db.execute('SELECT * FROM units WHERE name=?', (unit,)).fetchone()
            if old is None:
                db.execute('INSERT INTO units(name,state,down_since) VALUES(?,?,?)',
                           (unit, 'up' if healthy else 'down', None if healthy else now))
                continue
            if healthy:
                if old['state'] == 'down':
                    if old['alert_queued']:
                        db.execute('INSERT OR IGNORE INTO messages(unit,incident_id,kind,created) VALUES(?,?,?,?)',
                                   (unit, old['incident_id'], 'recovered', now))
                        LOG.info('%s recovered, recovery event queued', unit)
                    db.execute('UPDATE units SET state=?,down_since=NULL,alert_queued=0 WHERE name=?',
                               ('up', unit))
                continue
            # Currently unhealthy.
            if old['state'] != 'down':
                db.execute('UPDATE units SET state=?,down_since=?,incident_id=incident_id+1,alert_queued=0 WHERE name=?',
                           ('down', now, unit))
                LOG.info('%s down; observing for %ss', unit, threshold(unit, now))
            elif not old['alert_queued'] and old['down_since'] is not None and now-old['down_since'] >= threshold(unit, old['down_since']):
                db.execute('INSERT OR IGNORE INTO messages(unit,incident_id,kind,created) VALUES(?,?,?,?)',
                           (unit, old['incident_id'], 'failed', now))
                db.execute('UPDATE units SET alert_queued=1 WHERE name=?', (unit,))
                LOG.warning('%s sustained outage, failure event queued', unit)


import json
from datetime import datetime
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor
import http.client

EAST = ZoneInfo(os.getenv('VINYLPI_HEALTH_TIMEZONE', 'UTC'))
DASH = Path(os.getenv('VINYLPI_DASHBOARD_DIR', str(Path(__file__).resolve().parents[2] / 'vinylpi-dashboard')))
ALWAYS = set(UNITS) | {
    'alsaloop.service', 'darkice.service', 'icecast2.service',
    'plex-vinyl-pipe.service', 'plexmediaserver.service', 'threadfin.service',
    'vinyl-hls.service', 'nginx.service', 'tailscaled.service',
}

def threshold(unit, started):
    start = int(os.getenv('VINYLPI_NAS_GRACE_START_HOUR', '0'))
    end = int(os.getenv('VINYLPI_NAS_GRACE_END_HOUR', '5'))
    hour = datetime.fromtimestamp(started, EAST).hour
    return int(os.getenv('VINYLPI_NAS_GRACE_SECONDS', '4500')) if unit.startswith('NAS/') and start <= hour < end else 180

def system():
    rows = json.loads(subprocess.check_output(
        ['systemctl','list-units','--all','--type=service','--output=json','--no-pager'],timeout=8))
    if not rows or not any(x['unit']=='dbus.service' for x in rows):
        raise ValueError('service inventory missing')
    states = {'System inventory':True}
    enabled=subprocess.check_output(['systemctl','list-unit-files','--type=service','--state=enabled','--no-legend','--no-pager','--plain'],text=True,timeout=8)
    expected=set(ALWAYS)
    candidates=[line.split()[0] for line in enabled.splitlines() if line.strip() and '@' not in line and line.split()[0] not in ('NetworkManager-dispatcher.service','vinylpi-boot-notify.service')]
    if candidates:
        properties=subprocess.check_output(['systemctl','show','--property=Id,Type,TriggeredBy,LoadState','--no-pager',*candidates],text=True,timeout=8)
        for block in properties.strip().split('\n\n'):
            props=dict(line.split('=',1) for line in block.splitlines() if '=' in line)
            if props.get('LoadState')=='loaded' and props.get('Type') in ('simple','forking','notify','notify-reload','exec','idle') and not props.get('TriggeredBy'):
                expected.add(props['Id'])
    for x in rows:
        name = x['unit']
        if x['load']=='loaded' or x['active']=='failed':
            states[name] = x['active']!='failed' and x['sub']!='auto-restart' and (
                name not in expected or x['active'] in ('active','reloading','refreshing'))
    for name in expected - states.keys():
        states[name] = False
    # The LG catalog refresh is a scheduled job. Its failures remain in journald.
    for ignored in os.getenv('VINYLPI_HEALTH_IGNORE_SERVICES', '').split(','):
        if ignored.strip(): states.pop(ignored.strip(), None)
    return states

def nas():
    raw = subprocess.check_output([str(DASH/'.venv/bin/python'),'-B','-c',
        'import json; from dashboard.nas_monitor import sample; print(json.dumps(sample(force=True)["devices"]))'],
        cwd=DASH, timeout=33)
    return nas_states(json.loads(raw))

def nas_states(devices):
    result = {'NAS sampling': True}
    for device in devices:
        prefix = 'NAS/' + str(device.get('id', 'unknown')) + '/'
        peer = device.get('tailscale')
        result[prefix + 'Tailscale'] = peer.get('online') if peer else None
        for label, ok in device.get('checks', {}).items():
            result[prefix + str(label)] = bool(ok)
    return result

def endpoint(port,path):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=3)
    try:
        c.request('GET',path)
        return c.getresponse().status==200
    except (OSError,http.client.HTTPException):
        return False
    finally:
        c.close()

def sample_all():
    result={}
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs={pool.submit(fn):key for fn,key in [(system,'System inventory'),(nas,'NAS sampling')]}
        probes={pool.submit(endpoint,port,path):name for port,path,name in [
            (8780,'/health','Dashboard HTTP'),(5001,'/status','E-paper HTTP'),
            (32400,'/identity','Local Plex HTTP')]}
        for job,key in jobs.items():
            try:
                result.update(job.result())
            except Exception as e:
                LOG.warning('%s unavailable (%s)',key,type(e).__name__)
                result[key]=False
        for job,key in probes.items():
            result[key]=job.result()
    return result

def describe(rows):
    groups={}
    for row in rows:
        name=row['unit']
        host,label=name.split('/',1) if name.startswith('NAS/') else ('VinylPi',name.removesuffix('.service'))
        groups.setdefault(host,[]).append(label)
    lines=[]
    for host,labels in groups.items():
        advice=''
        if rows[0]['kind']=='failed':
            if host!='VinylPi':
                advice=('Check NAS power and Tailscale connectivity first.' if len(labels)>1 or 'Tailscale' in labels
                    else 'Check the NAS application and its listening port.')
            elif 'tailscaled' in labels:
                advice='Check Pi Tailscale connectivity before troubleshooting the NAS.'
            elif 'icecast2' in labels or 'darkice' in labels:
                advice='Check Icecast and DarkIce logs before downstream audio services.'
            elif 'NAS sampling' in labels or 'System inventory' in labels:
                advice='Check the health monitor journal. Some checks could not run.'
            else:
                advice='Check service status and recent logs on VinylPi.'
        lines.append(host+' — '+', '.join(sorted(labels))[:280]+'\n'+advice)
    return '\n'.join(lines)[:1200]

async def deliver(db, now, sender=notify):
    rows=db.execute("""SELECT * FROM messages m WHERE delivered IS NULL AND next_try<=?
        AND NOT EXISTS (SELECT 1 FROM messages x WHERE x.unit=m.unit AND x.id<m.id AND x.delivered IS NULL)
        ORDER BY id""",(now,)).fetchall()
    for kind,title in [('failed','VinylPi services unavailable'),('recovered','VinylPi services recovered')]:
        batch=[r for r in rows if r['kind']==kind]
        if not batch:
            continue
        try:
            ok=bool(await asyncio.wait_for(sender('health',title,describe(batch),DASHBOARD_URL),35))
        except Exception:
            ok=False
        with db:
            db.executemany("""UPDATE messages SET attempts=attempts+1, delivered=?, next_try=?, last_error=?
                WHERE id=? AND delivered IS NULL""",[(now if ok else None,now+180,'' if ok else 'Discord delivery failed',r['id']) for r in batch])
        LOG.info('%s group (%d) %s',kind,len(batch),'delivered' if ok else 'queued for retry')

async def run_once(path=DB, sampler=sample_unit, sender=notify, now=None):
    now = time.time() if now is None else now
    db = connect(path)
    try:
        observations = sample_all() if sampler is sample_unit else {unit: sampler(unit) for unit in UNITS}
        if observations.get('System inventory'):
            for row in db.execute("SELECT name FROM units WHERE state='down'"):
                name=row['name']
                if name.endswith('.service') and name not in observations:
                    observations[name]=sample_unit(name)
        update_states(db, observations, now)
        await deliver(db, now, sender)
    finally:
        db.close()


async def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / 'incidents.db'
        values = {unit: True for unit in UNITS}
        sent = []
        async def fake_sender(category, title, body, url):
            sent.append((category, title, body, url))
            return True
        def fake_sample(unit):
            return values[unit]
        await run_once(path, fake_sample, fake_sender, 1000)
        values[UNITS[0]] = False
        await run_once(path, fake_sample, fake_sender, 1060)
        await run_once(path, fake_sample, fake_sender, 1180)
        assert not sent, 'Premature alert'
        await run_once(path, fake_sample, fake_sender, 1240)
        assert len(sent) == 1 and 'unavailable' in sent[0][1]
        await run_once(path, fake_sample, fake_sender, 1300)
        assert len(sent) == 1, 'Duplicate failure alert'
        values[UNITS[0]] = True
        await run_once(path, fake_sample, fake_sender, 1360)
        assert len(sent) == 2 and 'recovered' in sent[1][1]
        await run_once(path, fake_sample, fake_sender, 1420)
        assert len(sent) == 2, 'Duplicate recovery alert'
        # Retry failure, then send recovery in correct order.
        sent.clear()
        values[UNITS[1]] = False
        await run_once(path, fake_sample, fake_sender, 1500)
        async def failing_sender(*args):
            raise NotificationError('Simulated failure')
        await run_once(path, fake_sample, failing_sender, 1690)
        values[UNITS[1]] = True
        await run_once(path, fake_sample, fake_sender, 1750)
        assert len(sent) == 0, 'Recovery must wait for failed alert retry'
        await run_once(path, fake_sample, fake_sender, 1880)
        assert len(sent) == 1 and 'unavailable' in sent[0][1]
        await run_once(path, fake_sample, fake_sender, 1940)
        assert len(sent) == 2 and 'recovered' in sent[1][1]
    print('PASS: 3-minute debounce and single failure alert')
    print('PASS: Recovery alert and no duplicates')
    print('PASS: Failed sends retry, delivery order preserved')
    print('PASS: No real systemd queries, Discord messages, or production writes')


def main():
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    p = argparse.ArgumentParser()
    p.add_argument('--self-test', action='store_true')
    p.add_argument('--preview',action='store_true')
    args = p.parse_args()
    if args.preview:
        print(json.dumps(sample_all(),indent=2,sort_keys=True))
        return
    if args.self_test:
        asyncio.run(self_test())
    else:
        asyncio.run(run_once())


if __name__ == '__main__':
    main()

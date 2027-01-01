"""Independent D-project integration/concurrency verification; never uses .env DATABASE_URL.

Default: disposable SQLite. Optional --postgres-bin starts a NEW disposable
local PostgreSQL cluster. --prepared-cluster is only for a freshly initialized
project tmp_integrity_concurrency_* cluster with no neondb yet.
"""
import argparse
import concurrent.futures
import contextlib
import csv
import http.cookiejar
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter, defaultdict
from decimal import Decimal

ROOT = Path(__file__).resolve().parents[1]
assert Path.cwd().resolve() == ROOT, 'Run from the D project root'
PASS = 0


def check(label, condition):
    global PASS
    assert condition, label
    PASS += 1
    print('PASS:', label, flush=True)


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


class Client:
    def __init__(self, base, secure_cookies=False):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar))
        self.secure_cookies = secure_cookies

    def req(self, path, payload=None, status=200, raw=False, headers=None, timeout=25):
        headers = dict(headers or {})
        if self.secure_cookies and list(self.jar):
            # Only for our loopback simulation of an HTTPS deployment.
            headers['Cookie'] = '; '.join(c.name + '=' + c.value for c in self.jar)
        data = None
        if payload is not None:
            data = json.dumps(payload).encode()
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            r = self.opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as error:
            r = error
        with r:
            body, code, resp_headers = r.read(), r.code, r.headers
        assert code == status, f'{path}: expected {status}, got {code}: {body[:350]!r}'
        return (body, resp_headers) if raw else json.loads(body)


@contextlib.contextmanager
def server(dburl, work, name, overrides=None, host="127.0.0.1", port=None, failure_flag=None):
    env = os.environ.copy()
    env.update(TESTING='true', DATABASE_URL=dburl, SESSION_SECRET='isolated-verification-only-long-secret',
               UPLOAD_DIR=str(work / 'uploads'), PRODUCTION='false', RENDER='false', PYTHONDONTWRITEBYTECODE='1')
    env.pop('PUBLIC_BASE_URL', None)  # Read the actual D .env for the LAN test.
    env.pop('RENDER_EXTERNAL_URL', None)
    env.update(overrides or {})
    port = port or free_port()
    logfile = work / (name + '.log')
    base = f'http://127.0.0.1:{port}'
    with logfile.open('wb') as log:
        # Read a stop signal from stdin so Windows' venv launcher and the
        # Python child both exit normally, releasing database/log handles.
        runner = '''import sys, threading, uvicorn
from pathlib import Path
from sqlalchemy import event
from sqlalchemy.exc import OperationalError
from app.core.database import engine
if sys.argv[3]:
    flag = Path(sys.argv[3])
    @event.listens_for(engine, "before_cursor_execute")
    def fail_health(conn, cursor, statement, parameters, context, executemany):
        if flag.exists() and statement.strip().upper() == "SELECT 1":
            raise OperationalError(statement, parameters, Exception("simulated private database failure"))
server = uvicorn.Server(uvicorn.Config("app.main:app", host=sys.argv[2], port=int(sys.argv[1])))
def stop():
    sys.stdin.readline()
    server.should_exit = True
threading.Thread(target=stop, daemon=True).start()
server.run()
'''
        proc = subprocess.Popen([sys.executable, '-B', '-c', runner, str(port), host, str(failure_flag or '')],
                                cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    raise RuntimeError(logfile.read_text(errors='replace'))
                if 'Application startup complete.' in logfile.read_text(errors='replace'):
                    try:
                        if Client(base).req('/health',timeout=1)['status'] == 'ok':
                            break
                    except OSError:
                        pass
                time.sleep(.1)
            else:
                raise RuntimeError('Startup timeout: ' + logfile.read_text(errors='replace'))
            yield base
        finally:
            if proc.poll() is None:
                try:
                    proc.stdin.write(b'\n'); proc.stdin.flush()
                    proc.wait(timeout=15)
                except (OSError, subprocess.TimeoutExpired):
                    proc.terminate(); proc.wait(timeout=15)
            if proc.stdin:
                proc.stdin.close()


@contextlib.contextmanager
def isolated_db(work, args):
    if not args.postgres_bin and not args.prepared_cluster:
        yield 'sqlite:///' + (work / 'isolated.sqlite3').as_posix(), 'SQLite (isolated file)'
        return
    binpath = Path(args.postgres_bin or r'C:\Program Files\PostgreSQL\18\bin').resolve()
    data = work / 'pgdata'
    if args.prepared_cluster:
        data = Path(args.prepared_cluster).resolve()
        # Refuse an arbitrary existing PostgreSQL data directory.
        assert data.name == 'pgdata' and data.parent.parent == ROOT and re.fullmatch(r'tmp_integrity_concurrency_[a-f0-9]{32}', data.parent.name)
        assert (data / 'PG_VERSION').exists() and not (data / 'postmaster.pid').exists()
    else:
        subprocess.run([str(binpath / 'initdb.exe'), '-D', str(data), '-U', 'cafe_verify', '--auth=trust', '--encoding=UTF8', '--no-locale'],
                       check=True, timeout=240, capture_output=True)
    import psycopg
    port = free_port()
    pglog = work / 'postgres.log'
    with pglog.open('wb') as log:
        pg = subprocess.Popen([str(binpath / 'postgres.exe'), '-D', str(data), '-h', '127.0.0.1', '-p', str(port), '-c', 'timezone=UTC', '-c', 'max_connections=40'], stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(150):
                if pg.poll() is not None:
                    raise RuntimeError(pglog.read_text(errors='replace'))
                try:
                    with psycopg.connect(host='127.0.0.1', port=port, user='cafe_verify', dbname='postgres', connect_timeout=1, autocommit=True) as c:
                        assert c.execute("SELECT current_database(), inet_server_addr()::text").fetchone()[0] == 'postgres'
                        assert not c.execute("SELECT 1 FROM pg_database WHERE datname='neondb'").fetchone(), 'Refusing to use an existing neondb'
                        c.execute('CREATE DATABASE neondb')
                    break
                except psycopg.OperationalError:
                    time.sleep(.2)
            else:
                raise RuntimeError('Local PostgreSQL startup timeout: ' + pglog.read_text(errors='replace'))
            url = f'postgresql+psycopg://cafe_verify@127.0.0.1:{port}/neondb'
            yield url, 'PostgreSQL (new local cluster, never Neon)'
        finally:
            if pg.poll() is None:
                result = subprocess.run([str(binpath / 'pg_ctl.exe'), '-D', str(data), '-m', 'fast', '-w', 'stop'], capture_output=True, timeout=30)
                if result.returncode != 0 and pg.poll() is None:
                    pg.terminate()
                pg.wait(timeout=15)


def integrity():
    py = list((ROOT / 'app').rglob('*.py'))
    for file in py:
        compile(file.read_bytes(), str(file), 'exec')
    check(f'{len(py)} Python modules compile', bool(py))
    assets = set()
    for file in list((ROOT / 'frontend').glob('*.html')) + list((ROOT / 'app/static/css').glob('*.css')) + list((ROOT / 'app/static/js').glob('*.js')):
        assets.update(re.findall(r'/static/[\w./-]+\.(?:png|jpg|jpeg|webp|js|css|svg)', file.read_text(encoding='utf-8')))
    missing = [asset for asset in assets if not (ROOT / 'app' / asset.lstrip('/')).is_file()]
    check(f'all {len(assets)} referenced static files exist', not missing)
    for rel in ('frontend/index.html','frontend/landing.html','frontend/invalid_qr.html','requirements.txt','.env.example','.gitignore','README.md'):
        assert (ROOT / rel).is_file(), rel
    check('frontend and runtime configuration files present', True)
    print('Referenced static assets:', ', '.join(sorted(assets)), flush=True)
    for rel in ('app/static/js/app.js','app/static/js/qr.js'):
        subprocess.run(['node','--check',rel],check=True)
    check('JavaScript syntax', True)


def test(dburl, work, label):
    print('DATABASE:', label, flush=True)
    expected = {}
    results = {}
    creds = {'username':'isolated_admin', 'password':'isolated-only-password-123'}
    with server(dburl, work, 'lan') as base:
        a, anonymous = Client(base), Client(base)
        check('clean D project startup and OpenAPI imports', '/api/guest/orders' in anonymous.req('/openapi.json')['paths'])
        root, headers = anonymous.req('/',raw=True)
        check('logged-out root is public HTML, no dashboard shell or redirect', b'Admin Login' in root and b'Customer QR Ordering' in root and b'id="shell"' not in root and b'<script' not in root and headers.get('Location') is None)
        adminpage, _ = anonymous.req('/admin',raw=True)
        check('admin route contains login interface', b'authForm' in adminpage and b'Admin login' in adminpage and b'id="shell" class="shell" hidden' in adminpage)
        check('customer QR information opens independently', b'Scan the QR code on your table' in anonymous.req('/customer',raw=True)[0])
        protected = ['/api/state','/api/bills','/api/menu','/api/tables','/api/kitchen/orders','/api/reports/summary','/api/export','/api/tables/1/qr']
        for path in protected: anonymous.req(path,status=401)
        check('all 8 admin read APIs reject unauthenticated calls',True)
        check('single admin setup',a.req('/api/setup',creds)['ok']); a.req('/api/logout',{})
        check('admin login works; anonymous session remains unauthenticated',a.req('/api/login',creds)['ok'] and a.req('/api/session')['authenticated'] and not anonymous.req('/api/session')['authenticated'])
        check('root remains public even when admin authenticated',b'id="shell"' not in a.req('/',raw=True)[0])
        assert a.req('/api/menu',{'type':'category','name':'Concurrency test category'})['ok']
        cat = next(c['id'] for c in a.req('/api/menu')['categories'] if c['name']=='Concurrency test category')
        names = ['Shared Item'] + [f'Guest Unique {i:02d}' for i in range(1,13)] + [f'Counter Unique {i:02d}' for i in range(4)]
        prices = {name:Decimal(10+i) + Decimal('0.25') for i,name in enumerate(names)}
        for name in names:
            assert a.req('/api/menu',{'type':'item','name':name,'category_id':cat,'price':float(prices[name]),'image':''})['ok']
        items = {i['name']:i for i in a.req('/api/menu')['items']}
        tables = [t for t in a.req('/api/tables') if t['name']!='Parcel']
        qr = {}
        for table in tables:
            url = a.req(f'/api/tables/{table["id"]}/qr',headers={'Host':'untrusted.invalid'})['url']
            parsed = urllib.parse.urlsplit(url); q = urllib.parse.parse_qs(parsed.query)
            assert parsed.scheme=='http' and parsed.netloc=='192.168.1.41:8000' and parsed.path=='/order'
            assert q['table_id']==[str(table['id'])] and q['table']==[table['name']]
            qr[table['id']] = (parsed,q['token'][0])
            guest_menu = anonymous.req('/api/guest/menu?'+parsed.query)
            assert guest_menu['table']==table['name'] and len(guest_menu['items'])==len(items)
            assert b'id="guest"' in anonymous.req(parsed.path+'?'+parsed.query,raw=True)[0]
        check(f'all {len(tables)} table QR URLs use actual D .env LAN origin, correct table ID and signed token; direct QR and menu routes reachable',True)
        parsed, token = qr[tables[0]['id']]
        legacy = urllib.parse.urlencode({'table':tables[0]['name'],'token':token})
        anonymous.req('/order?'+legacy,raw=True); anonymous.req('/api/guest/menu?'+legacy)
        check('existing signed QR links without explicit table_id remain compatible',True)
        for fields in ({'table_id':tables[1]['id'],'table':tables[0]['name'],'token':token}, {'table_id':tables[0]['id'],'table':tables[1]['name'],'token':token}, {'table_id':tables[0]['id'],'table':tables[0]['name'],'token':'invalid-signature'}):
            q = urllib.parse.urlencode(fields)
            anonymous.req('/order?'+q,status=403,raw=True); anonymous.req('/api/guest/menu?'+q,status=403)
        anonymous.req('/order',status=403,raw=True)
        check('tampered ID, wrong table name, invalid signature and missing QR safely rejected', True)
        for url in ('/static/css/app.css','/static/js/app.js','/static/js/qr.js','/static/branding/brand-1.png','/static/branding/chill-boy-logo.webp','/static/branding/chill-boy.jpg','/static/branding/chill-boy-print.png'):
            assert len(anonymous.req(url,raw=True)[0])>100
        check('all 7 referenced runtime/static assets served',True)
        def line(name,qty): return {'id':items[name]['id'],'qty':qty}
        def expect(payload, source, table, phone, name):
            return {'request':payload,'source':source,'table_id':table['id'],'table_name':table['name'],'phone':phone,'customer':name,'lines':payload['lines'],'payment':'Pending','status':'New'}
        def make_counter(i):
            table = tables[i%len(tables)]; name=f'Counter Person {i:02d}'; phone=f'00000010{i:02d}'
            payload={'request_id':str(uuid.uuid4()),'customer':name,'phone':phone,'table_name':table['name'],'note':'isolated test','lines':[line(f'Counter Unique {i:02d}',i+1),line('Shared Item',1)]}
            return payload,expect(payload,'COUNTER',table,phone,name)
        seed,seed_expected = make_counter(0); seed_response=a.req('/api/bills',seed); expected[seed_response['id']]=seed_expected; results[seed_response['id']]=seed_response
        guest_payloads=[]
        for i in range(1,13):
            table=tables[(i-1)%len(tables)]; name=f'Guest Person {i:02d}'; phone=f'00000000{i:02d}'
            payload={'request_id':str(uuid.uuid4()),'name':name,'phone':phone,'table_token':qr[table['id']][1],'lines':[line(f'Guest Unique {i:02d}',i),line('Shared Item',1)]}
            guest_payloads.append((payload,expect(payload,'QR_GUEST',table,phone,name)))
        # 12 independent guests, one duplicate of guest 1, and one counter worker
        # release together. Counter worker creates 3 orders and changes seed status/payment.
        barrier=threading.Barrier(14)
        def guest_worker(payload):
            client=Client(base); barrier.wait(timeout=10); return client.req('/api/guest/orders',payload)
        def counter_worker():
            barrier.wait(timeout=10); output=[]
            for i in range(1,4):
                payload,e=make_counter(i); r=a.req('/api/bills',payload); output.append((r,e))
                if i==1:
                    assert a.req('/api/status/'+seed_response['id'],{'status':'Preparing'})['ok']
                    assert a.req('/api/payment/'+seed_response['id'],{'payment':'Offline'})['ok']
            return output
        started=time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=14) as ex:
            guest_futures=[ex.submit(guest_worker,p) for p,_ in guest_payloads]
            dup=ex.submit(guest_worker,guest_payloads[0][0]); counter=ex.submit(counter_worker)
            guest_results=[f.result() for f in guest_futures]; duplicate=dup.result(); counter_results=counter.result()
        elapsed=time.perf_counter()-started
        print(f'Concurrent wave: 14 workers, 13 guest POSTs (12 distinct plus one duplicate), 3 counter creations, 2 status/payment updates; {elapsed:.3f}s',flush=True)
        check('concurrent duplicate got exactly the original UUID and display number',duplicate['id']==guest_results[0]['id'] and duplicate['display_number']==guest_results[0]['display_number'])
        for r,(_,e) in zip(guest_results,guest_payloads): expected[r['id']]=e;results[r['id']]=r
        for r,e in counter_results: expected[r['id']]=e;results[r['id']]=r
        expected[seed_response['id']]['status']='Preparing';expected[seed_response['id']]['payment']='Offline'
        check('12 unique QR orders plus 4 unique counter orders',len(expected)==16 and len({r['id'] for r in guest_results})==12 and len({r['display_number'] for r in results.values()})==16 and all(uuid.UUID(k) for k in expected))
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            replay=list(ex.map(lambda _:Client(base).req('/api/guest/orders',guest_payloads[0][0]),range(6)))
        check('six simultaneous retries reused original UUID',all(r['id']==guest_results[0]['id'] for r in replay))
        changed={**guest_payloads[0][0],'name':'Different customer'}; Client(base).req('/api/guest/orders',changed,status=409)
        check('different payload with same request ID rejected (409)',True)
        # An admin can change kitchen and payment of different orders independently.
        g1,g2=guest_results[:2]
        a.req('/api/status/'+g1['id'],{'status':'Ready'}); a.req('/api/payment/'+g2['id'],{'payment':'Online'})
        expected[g1['id']]['status']='Ready';expected[g2['id']]['payment']='Online'
        for r in (g1,g2):
            data=Client(base).req('/api/guest/orders/'+r['id']+'?token='+urllib.parse.quote(r['session_token']))
            assert data['payment']==expected[r['id']]['payment'] and data['status']==expected[r['id']]['status']
        check('guest status lookup reflects only targeted kitchen/payment changes; Ready still Pending',True)
        Client(base).req('/api/guest/orders/'+g2['id']+'?token='+urllib.parse.quote(g1['session_token']),status=403)
        check('one guest cannot view another guest order using its status token',True)
        bills=a.req('/api/bills'); check('no duplicates, lost or overwritten orders',len(bills)==16 and {b['id'] for b in bills}==set(expected))
        expected_total=Decimal('0'); pay=defaultdict(Decimal); item_qty=Counter(); table_total=defaultdict(Decimal)
        for bill in bills:
            e=expected[bill['id']]
            for field in ('customer','phone','table_name','source','status','payment'): assert bill[field]==e[field],(field,bill['id'])
            assert sorted((l['id'],l['qty']) for l in bill['lines'])==sorted((l['id'],l['qty']) for l in e['lines'])
            total=sum(Decimal(str(l['price']))*l['qty'] for l in bill['lines']);assert Decimal(str(bill['total']))==total
            expected_total+=total; pay[bill['payment']]+=total;table_total[bill['table_name']]+=total
            for l in bill['lines']:item_qty[l['name']]+=l['qty']
        check('every customer name, phone, table, source, items, quantities, price, status and payment correct',True)
        report=a.req('/api/reports/summary')
        check('report totals/counts and payment totals exactly reconcile',report['bill_count']==16 and report['qr_count']==12 and report['counter_count']==4 and Decimal(str(report['total_sales']))==expected_total and all(Decimal(str(report[k.lower()+'_total']))==pay[k] for k in ('Online','Offline','Pending')))
        check('report table counts and item quantities match all orders',{s['name']:s['quantity'] for s in report['item_sales']}==dict(item_qty) and {s['table']:Decimal(str(s['total'])) for s in report['table_sales']}==dict(table_total))
        csv_data=a.req('/api/export',raw=True)[0]; rows=list(csv.DictReader(io.StringIO(csv_data.decode())))
        check('CSV has exactly 16 unique records',len(rows)==16 and len({r['Order UUID'] for r in rows})==16)
        print('Report reconciliation:',str(expected_total), 'Online',str(pay['Online']),'Offline',str(pay['Offline']),'Pending',str(pay['Pending']),flush=True)
        from sqlalchemy import create_engine,text
        engine=create_engine(dburl)
        try:
            with engine.connect() as c:
                counts=c.execute(text('SELECT count(*),count(DISTINCT order_uuid),count(DISTINCT display_number),count(DISTINCT request_id) FROM orders')).one()
                check('DB unique constraints: 16 rows / UUIDs / display numbers / request IDs',tuple(counts)==(16,16,16,16))
                for row in c.execute(text('SELECT customer_name, phone, table_id, source FROM orders')):
                    e=next(e for e in expected.values() if e['customer']==row.customer_name)
                    assert (row.phone,row.table_id,row.source)==(e['phone'],e['table_id'],e['source'])
                check('database-level table_id, phone and order source integrity',True)
                check('database contains exactly 32 correct line records',c.scalar(text('SELECT count(*) FROM order_items'))==32)
        finally: engine.dispose()
    # A completely new Python process simulates a clean PowerShell restart.
    with server(dburl,work,'restart') as base:
        a=Client(base); a.req('/api/login',creds)
        check('fresh process restart preserves all 16 unique orders and report totals',len(a.req('/api/bills'))==16 and Decimal(str(a.req('/api/reports/summary')['total_sales']))==expected_total)
    with server(dburl,work,'production',{'PRODUCTION':'true','PUBLIC_BASE_URL':'https://cafe-verification.onrender.com'}) as base:
        a=Client(base,secure_cookies=True); a.req('/api/login',creds)
        u=a.req('/api/tables/1/qr')['url']; q=urllib.parse.urlsplit(u)
        check('production configuration uses supplied HTTPS origin (simulated, no external request)',q.scheme=='https' and q.netloc=='cafe-verification.onrender.com' and q.path=='/order')
    with server(dburl,work,'render-fallback',{'RENDER':'true','PUBLIC_BASE_URL':'http://192.168.1.41:8000','RENDER_EXTERNAL_URL':'https://render-verification.onrender.com'}) as base:
        a=Client(base,secure_cookies=True);a.req('/api/login',creds)
        check('Render external HTTPS fallback never emits LAN HTTP',a.req('/api/tables/1/qr')['url'].startswith('https://render-verification.onrender.com/order?'))
    with server(dburl,work,'invalid-origin',{'PRODUCTION':'true','PUBLIC_BASE_URL':'http://127.0.0.1:8000'}) as base:
        a=Client(base,secure_cookies=True);a.req('/api/login',creds)
        err=a.req('/api/tables/1/qr',status=503)
        check('invalid production origin fails safely, no placeholder URL returned','url' not in err)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--postgres-bin');parser.add_argument('--prepared-cluster');args=parser.parse_args()
    integrity()
    with tempfile.TemporaryDirectory(prefix='tmp_verify_',dir=ROOT) as workstr:
        work=Path(workstr)
        with isolated_db(work,args) as (url,label):
            test(url,work,label)
    print(f'ALL {PASS} CHECKS PASSED',flush=True)


if __name__=='__main__': main()

"""Independent isolated health, void and LAN checks. Never uses Neon."""
import argparse
import concurrent.futures
import csv
import io
import tempfile
import threading
import urllib.parse
import uuid
from datetime import date, timedelta
from pathlib import Path

import verify_project as v

def run(dburl, work, label, lan=False):
    print('DATABASE:',label,flush=True)
    flag=work/'simulate-health-failure'
    creds={'username':'void_test_admin','password':'isolated-void-password-123'}
    with v.server(dburl,work,'void',host='0.0.0.0' if lan else '127.0.0.1',
                  port=8000 if lan else None,failure_flag=flag) as base:
        a,anon=v.Client(base),v.Client(base)
        v.check('health 200 safe exact JSON',anon.req('/health')=={'status':'ok','database':'ok'})
        flag.touch()
        v.check('database connectivity error returns safe HTTP 503',anon.req('/health',status=503)=={'status':'unavailable','database':'unavailable'})
        flag.unlink()
        v.check('health recovers after connectivity restored',anon.req('/health')['database']=='ok')
        a.req('/api/setup',creds);a.req('/api/logout',{});a.req('/api/login',creds)
        cat=a.req('/api/menu')['categories'][0]['id']
        a.req('/api/menu',{'type':'item','name':'Isolated sample','category_id':cat,'price':25.50,'image':''})
        item=a.req('/api/menu')['items'][0]['id']
        table=next(t for t in a.req('/api/tables') if t['name']=='Table 1')
        qr=a.req('/api/tables/'+str(table['id'])+'/qr')['url']
        parsed=urllib.parse.urlsplit(qr);q=urllib.parse.parse_qs(parsed.query)
        assert parsed.netloc=='192.168.1.41:8000' and q['table_id']==[str(table['id'])]
        guest=anon
        if lan:
            guest=v.Client(parsed.scheme+'://'+parsed.netloc)
        v.check('QR direct guest page and guest menu reachable'+(' via actual LAN interface' if lan else ' via loopback'),
                b'id="guest"' in guest.req('/order?'+parsed.query,raw=True)[0] and guest.req('/api/guest/menu?'+parsed.query)['table']==table['name'])
        bad=urllib.parse.urlencode({'table_id':table['id'],'table':table['name'],'token':'bad'})
        guest.req('/order?'+bad,status=403,raw=True);guest.req('/api/guest/menu?'+bad,status=403)
        v.check('tampered QR remains rejected',True)
        def payload(name,payment='Pending',qty=1):
            return {'request_id':str(uuid.uuid4()),'customer':name,'phone':'0123456789','table_name':table['name'],'payment':payment,'lines':[{'id':item,'qty':qty}]}
        unpaid_payload=payload('Unpaid duplicate')
        unpaid=a.req('/api/bills',unpaid_payload)
        paid=a.req('/api/bills',payload('Paid duplicate','Online',2))
        keep=a.req('/api/bills',payload('Keep this bill','Offline',4))
        g=guest.req('/api/guest/orders',{'request_id':str(uuid.uuid4()),'name':'Kitchen guest','table_token':q['token'][0],'lines':[{'id':item,'qty':3}]})
        gid=g['id'];a.req('/api/status/'+gid,{'status':'Preparing'})
        target='/api/bills/'+unpaid['id']+'/void'
        anon.req(target,{'reason':'Duplicate bill'},status=401)
        guest.req('/api/bills/'+gid+'/void',{'reason':'Duplicate bill'},status=401)
        v.check('anonymous and signed QR customer cannot void',True)
        a.req(target,{'reason':'   '},status=400)
        a.req(target,{},status=422)
        a.req('/api/status/'+unpaid['id'],{'status':'Cancelled'},status=400)
        v.check('reason required and direct status cancellation cannot bypass audit',True)
        # Eight simultaneous requests on one order with independent admin sessions.
        clients=[v.Client(base) for _ in range(8)]
        for c in clients:c.req('/api/login',creds)
        barrier=threading.Barrier(8)
        def void_again(pair):
            i,c=pair;barrier.wait(timeout=10)
            return c.req(target,{'reason':f'Duplicate bill ({i})'})
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results=list(pool.map(void_again,enumerate(clients)))
        result=results[0]
        v.check('8 concurrent voids preserve one immutable audit and original UUID',all(r==result for r in results) and result['id']==unpaid['id'] and result['status']=='Cancelled')
        v.check('unpaid cancelled payment, original amount/payment/items preserved',result['payment']=='Cancelled' and result['void']['original_payment']=='Pending' and result['void']['original_amount']==unpaid['total'] and result['lines']==unpaid['lines'] and result['void']['admin_username']==creds['username'] and bool(result['void']['voided_at']))
        v.check('repeat click retains first reason and creation replay cannot recreate bill',a.req(target,{'reason':'Different retry'})==result and a.req('/api/bills',unpaid_payload)==result)
        paid_result=a.req('/api/bills/'+paid['id']+'/void',{'reason':'Paid duplicate'})
        v.check('paid void preserves original payment without refund',paid_result['payment']=='Online' and paid_result['void']['original_payment']=='Online' and paid_result['status']=='Cancelled')
        kitchen_result=a.req('/api/bills/'+gid+'/void',{'reason':'Kitchen duplicate'})
        v.check('preparing kitchen order cancelled and guest sees cancellation',kitchen_result['void']['original_status']=='Preparing' and guest.req('/api/guest/orders/'+gid+'?token='+urllib.parse.quote(g['session_token']))['status']=='Cancelled')
        for id in (unpaid['id'],paid['id'],gid):
            a.req('/api/payment/'+id,{'payment':'Offline'},status=409)
            a.req('/api/status/'+id,{'status':'Ready'},status=409)
        v.check('void cannot be paid or revived',True)
        v.check('voided orders excluded from active unpaid and kitchen lists',not a.req('/api/bills?payment=Pending') and {b['id'] for b in a.req('/api/kitchen/orders')}=={keep['id']})
        state=a.req('/api/state');today=date.fromisoformat(state['today'])
        for start in (today,today-timedelta(days=6),today.replace(day=1),today-timedelta(days=40)):
            query='?'+urllib.parse.urlencode({'start':start.isoformat(),'end':today.isoformat()})
            report=a.req('/api/reports/summary'+query)
            assert report['bill_count']==1 and report['total_sales']==102 and report['offline_total']==102 and report['online_total']==0 and report['pending_total']==0
            assert report['cancelled_count']==3 and report['cancelled_amount']==153 and [b['id'] for b in report['bills']]==[keep['id']]
            rows=list(csv.DictReader(io.StringIO(a.req('/api/export'+query,raw=True)[0].decode())))
            assert len(rows)==1 and rows[0]['Order UUID']==keep['id']
        v.check('daily weekly monthly custom report counts, payments, revenue and CSV exclude all voids',True)
        v.check('dashboard cancelled count and amount separate from revenue',state['today_summary']['cancelled_count']==3 and state['today_summary']['cancelled_amount']==153 and state['today_summary']['total_sales']==102)
        # Check actual DB rows/history, not just JSON.
        from sqlalchemy import create_engine,text
        engine=create_engine(dburl)
        with engine.connect() as c:
            assert c.scalar(text('SELECT COUNT(*) FROM orders'))==4
            assert c.scalar(text('SELECT COUNT(*) FROM order_items'))==4
            assert c.scalar(text('SELECT COUNT(*) FROM order_voids'))==3
            assert c.scalar(text("SELECT COUNT(*) FROM order_status_history WHERE new_status='Cancelled'"))==3
            assert c.scalar(text("SELECT COUNT(*) FROM order_status_history WHERE old_status='Preparing' AND new_status='Cancelled'"))==1
        engine.dispose()
        v.check('database retained all original orders/items and one audit/history event per void',True)
        # Race three mutations against the same currently active bill.
        race=a.req('/api/bills',payload('Race test'))
        raceid=race['id']; barrier=threading.Barrier(3)
        def race_call(i):
            c=clients[i];barrier.wait(timeout=10)
            if i==0:return c.req('/api/bills/'+raceid+'/void',{'reason':'Race cancellation'})
            path,body=('/api/payment/'+raceid,{'payment':'Online'}) if i==1 else ('/api/status/'+raceid,{'status':'Preparing'})
            try:return c.req(path,body)
            except AssertionError as exc:
                assert 'got 409' in str(exc),str(exc)
                return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(race_call,range(3)))
        r=next(b for b in a.req('/api/bills') if b['id']==raceid)
        v.check('void wins final status in concurrent payment/status race',r['status']=='Cancelled' and r['void']['original_payment'] in ('Pending','Online') and r['void']['original_status'] in ('New','Preparing'))
        next_bill=a.req('/api/bills',payload('New bill after void'))
        v.check('voided display IDs and UUIDs never reused',next_bill['id'] not in {unpaid['id'],paid['id'],gid,keep['id'],raceid} and next_bill['display_number'] not in {unpaid['display_number'],paid['display_number'],g['display_number'],keep['display_number'],race['display_number']})
    with v.server(dburl,work,'restart') as base:
        a=v.Client(base);a.req('/api/login',creds)
        all_bills=a.req('/api/bills')
        v.check('audit, originals and cancelled status survive process restart',len(all_bills)==6 and len([b for b in all_bills if b['status']=='Cancelled' and b['void']])==4)
    print(f'ALL {v.PASS} HEALTH/VOID CHECKS PASSED',flush=True)

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--postgres-bin');parser.add_argument('--prepared-cluster');parser.add_argument('--lan',action='store_true')
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='tmp_void_verify_',dir=v.ROOT) as tmp:
        work=Path(tmp)
        with v.isolated_db(work,args) as (url,label):run(url,work,label,args.lan)

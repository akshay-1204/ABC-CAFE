const $=s=>document.querySelector(s);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money=n=>'₹'+Number(n||0).toLocaleString('en-IN',{maximumFractionDigits:2});
const paths={
 Dashboard:'<rect x="3" y="3" width="8" height="8" rx="2"/><rect x="15" y="3" width="6" height="8" rx="2"/><rect x="3" y="15" width="8" height="6" rx="2"/><rect x="15" y="15" width="6" height="6" rx="2"/>',
 Billing:'<path d="M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6"/>',
 Kitchen:'<path d="M3 14h18M5 14a7 7 0 0 1 14 0M10 5h4M12 5v2M3 18h18"/>',
 Tables:'<path d="M3 9h18v4H3zM6 13v8M18 13v8M6 9V4h12v5"/>',
 'Menu & Categories':'<path d="M4 4h7a3 3 0 0 1 3 3v14a4 4 0 0 0-4-3H4zM14 7a3 3 0 0 1 3-3h3v14h-2a4 4 0 0 0-4 3"/>',
 Reports:'<path d="M4 20h17M7 16v-5M12 16V5M17 16V8"/>',
 Archive:'<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v11h14V9M9 13h6"/>',
 Logout:'<path d="M10 4H4v16h6M9 12h12M17 8l4 4-4 4"/>',
 Sales:'<path d="M7 5h10M7 9h10M8 5c8 0 8 8 0 8l8 7"/>',
 Online:'<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M3 10h18M7 15h4"/>',
 Offline:'<rect x="3" y="6" width="18" height="12" rx="2"/><circle cx="12" cy="12" r="3"/>',
 Calendar:'<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v4M17 3v4M3 10h18"/>'
};
const icon=k=>'<svg class="ico" viewBox="0 0 24 24" aria-hidden="true">'+(paths[k]||paths.Dashboard)+'</svg>';
const pages=['Dashboard','Billing','Kitchen','Tables','Menu & Categories','Reports','Voided Bills','Archive','Logout'];
let lastSavedBill=null;
let S={categories:[],items:[],bills:[]}, page='Dashboard', category=0, cart={}, payment='Pending', query='', reportRange='Today', from='', to='';
let pendingRequests=0, kitchenData=null, reportData=null, pageLoad=0, backupProof=null;
async function api(url,data,form=false){
 pendingRequests++;$('#networkProgress').hidden=false;
 try{
  const r=await fetch(url,data===undefined?{}:{method:'POST',headers:form?{}:{'Content-Type':'application/json'},body:form?data:JSON.stringify(data)});
  if(!r.ok){
   const e=await r.json().catch(()=>({}));
   if(r.status===401 && !['/api/login','/api/setup'].includes(url) && !$('#shell').hidden){
    $('#shell').hidden=true;location.href='/admin';
   }
   const detail=typeof e.detail==='string'?e.detail:Array.isArray(e.detail)?e.detail.map(x=>x.msg).join('; '):'Request failed';
   throw Error(detail);
  }
  return await r.json();
 }finally{pendingRequests--;if(!pendingRequests)$('#networkProgress').hidden=true;}
}
// Keep one pending idempotency key per tab and submission type, including
// across refreshes after an uncertain network result. No auto-resubmission.
const orderAttempts=new Map();
function readOrderAttempt(path){
 try{
  const stored=JSON.parse(sessionStorage.getItem('cafePendingOrder:'+path)||'null');
  if(stored&&typeof stored.signature==='string'&&typeof stored.id==='string')return stored;
 }catch{}
 return orderAttempts.get(path);
}
function rememberOrderAttempt(path,attempt){
 orderAttempts.set(path,attempt);
 try{sessionStorage.setItem('cafePendingOrder:'+path,JSON.stringify(attempt));}catch{}
}
function clearOrderAttempt(path){
 orderAttempts.delete(path);
 try{sessionStorage.removeItem('cafePendingOrder:'+path);}catch{}
}
async function orderSignature(payload){
 const bytes=new TextEncoder().encode(JSON.stringify(payload));
 if(crypto.subtle){
  const digest=new Uint8Array(await crypto.subtle.digest('SHA-256',bytes));
  return 'sha256:'+Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('');
 }
 // HTTP on a private LAN can lack SubtleCrypto. This deterministic UI-only
 // fingerprint avoids storing raw contact details; the server independently
 // checks the full SHA-256 request fingerprint on every idempotent retry.
 let hash=0x6c62272e07bb014262b821756295c58dn;
 for(const byte of bytes)hash=BigInt.asUintN(128,(hash^BigInt(byte))*0x1000000000000000000013bn);
 return 'lan:'+hash.toString(16).padStart(32,'0');
}
async function orderApi(path,payload){
 const signature=await orderSignature(payload);
 let attempt=readOrderAttempt(path);
 if(!attempt||attempt.signature!==signature){
  const bytes=crypto.getRandomValues(new Uint8Array(16));
  bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;
  const hex=[...bytes].map(n=>n.toString(16).padStart(2,'0')).join('');
  const id=hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);
  attempt={signature,id};rememberOrderAttempt(path,attempt);
 }
 return api(path,{...payload,request_id:attempt.id});
}
function toast(m){
 const el=$('#toast'), target=$('#modal').open?$('#modal'):document.body;
 target.appendChild(el);el.textContent=m;el.style.display='block';
 clearTimeout(window.toastTimer);window.toastTimer=setTimeout(()=>el.style.display='none',4500);
}
function run(fn){return async(...args)=>{try{await fn(...args)}catch(e){toast(e.message||'Request failed')}}}
async function refresh(){S=await api('/api/state')}
async function loadPageData(){
 const ticket=++pageLoad, target=page;
 if(target==='Kitchen'){
  const data=await api('/api/kitchen/orders');
  if(ticket===pageLoad&&page===target){kitchenData=data;render();syncUnpaidNotice();}
 }else if(target==='Billing'){
  await refresh();if(ticket===pageLoad&&page===target)updateUnpaidBills();
 }else if(target==='Voided Bills'){
  await refresh();if(ticket===pageLoad&&page===target)render();
 }else if(target==='Reports'){
  const [start,end]=rangeDates(reportRange);
  const data=await api('/api/reports/summary?'+new URLSearchParams({start,end}));
  if(ticket===pageLoad&&page===target){reportData=data;render();}
 }
}
function navigate(p){
 if(p==='Logout'){run(async()=>{await api('/api/logout',{});location.href='/admin'})();return}
 if(p!=='Kitchen')hideUnpaidNotice();page=p;reportData=null;kitchenData=null;render();window.scrollTo(0,0);run(loadPageData)();
}
function head(title,sub){return '<div class="page-head"><div><span class="eyebrow">CHILL CHAPTER CAFE</span><h1>'+title+'</h1><p>'+sub+'</p></div></div>'}
function nav(){
 $('#nav').innerHTML=pages.map(p=>'<button class="'+(p===page?'active':'')+'" data-page="'+esc(p)+'">'+icon(p)+'<span>'+esc(p==='Menu & Categories'?'Menu':p)+'</span></button>').join('');
 $('#crumb').textContent=page;
}
function render(){nav();const views={'Dashboard':dashboard,'Billing':billing,'Kitchen':kitchen,'Tables':tables,'Menu & Categories':menu,'Reports':reports,'Voided Bills':voidedBills,'Archive':archive};$('#content').innerHTML=views[page]();if(page==='Billing')billingParts();}
const today=()=>S.today;
function shift(n){let d=new Date(today()+'T12:00:00');d.setDate(d.getDate()+n);return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-')}
const sum=(a,p)=>a.reduce((v,b)=>v+(b.status==='Cancelled'||(p&&b.payment!==p)?0:b.total),0);
function range(a,b){return S.bills.filter(x=>x.created.slice(0,10)>=a&&x.created.slice(0,10)<=b)}
function datestr(s){if(!s||!/^\d{4}-\d{2}-\d{2}$/.test(s))return '—';return new Date(s+'T12:00:00').toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'})}
function summaryCards(){return [['One Day Bills',today(), 'Today'],['Last 7 Days',shift(-6),'Week'],['This Month',today().slice(0,7)+'-01','Month'],['Whole Bills / Custom','0000-01-01','Custom']].map(([n,a,r])=>'<button class="summary" data-report="'+r+'"><span class="icon-box">'+icon('Calendar')+'</span><b>'+n+'</b><small>'+ (r==='Custom'?'Choose date range':range(a,today()).filter(b=>b.status!=='Cancelled').length+' bills · '+money(sum(range(a,today()))))+'</small></button>').join('')}
function billTable(b){return b.length?'<div class="scroll"><table><thead><tr><th>Bill</th><th>India time</th><th>Customer</th><th>Table</th><th>Source</th><th>Items</th><th>Payment</th><th>Total</th><th>Status</th><th>Actions</th></tr></thead><tbody>'+b.map(x=>'<tr><td>'+esc(orderLabel(x))+'</td><td>'+esc(new Date(x.created).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}))+'</td><td>'+esc(x.customer)+'</td><td>'+esc(x.table_name)+'</td><td>'+esc(x.source==='QR_GUEST'?'QR Guest':'Counter')+'</td><td>'+x.lines.map(l=>l.qty+' × '+esc(l.name)).join(', ')+'</td><td>'+esc(x.payment)+'</td><td>'+money(x.total)+'</td><td>'+esc(x.status)+'</td><td><button class="secondary" data-printbill="'+x.id+'">Print Bill</button> <button class="secondary" data-detail="'+x.id+'">Details</button>'+voidButton(x)+'</td></tr>').join('')+'</tbody></table></div>':'<div class="empty">No bills in this period yet.</div>'}
function voidButton(b){
 return b.status!=='Cancelled'&&!b.archived?'<button type="button" class="danger" data-void="'+esc(b.id)+'">Void Bill</button>':'';
}
function getBill(id){return S.bills.find(b=>b.id===id)||kitchenData?.find(b=>b.id===id)||(lastSavedBill?.id===id?lastSavedBill:null);}
function billIdentity(b){
 return '<p><b>'+esc(orderLabel(b))+'</b></p><p>Order ID: '+esc(b.id)+'</p><p>Customer: '+esc(b.customer)+'</p><p>Table: '+esc(b.table_name)+'</p><p>Total: <b>'+money(b.total)+'</b></p><p>Payment: '+esc(b.payment)+'</p>';
}
function showBillDetails(id){
 const b=getBill(id);if(!b)throw Error('Bill not found.');
 modal('<h2>Bill details</h2>'+billIdentity(b)+'<ul>'+b.lines.map(l=>'<li>'+l.qty+' x '+esc(l.name)+' - '+money(l.subtotal)+'</li>').join('')+'</ul>'+(b.status==='Cancelled'?'<p><b>VOIDED - NOT PAYABLE</b></p><p>'+esc(b.void?.reason||'Legacy cancellation')+'</p>':'')+'<div class="actions"><button type="button" class="secondary" data-printbill="'+esc(id)+'">Reprint Bill</button>'+voidButton(b)+'<button type="button" class="secondary" data-close>Close</button></div>');
}
function showVoidBill(id){
 const b=getBill(id);if(!b||b.archived||b.status==='Cancelled')throw Error('Only active, non-voided bills can be voided.');
 modal('<form id="voidForm"><h2>Are you sure you want to void this bill?</h2>'+billIdentity(b)+(b.payment!=='Pending'?'<p class="muted">Paid bill: this does not issue a refund. Handle any refund separately.</p>':'')+'<label>Reason<input name="reason" required maxlength="250" value="Duplicate bill"></label><input type="hidden" name="id" value="'+esc(id)+'"><div class="actions"><button type="submit" class="danger">Confirm Void Bill</button><button type="button" class="secondary" data-close>Keep Bill</button></div></form>');
}
function billingListHtml(){return '<h2>Bill list</h2>'+billTable(S.bills.filter(b=>!b.archived&&b.status!=='Cancelled'));}
function voidedBills(){
 const bills=S.bills.filter(b=>b.status==='Cancelled');
 return head('Voided Bills','Cancelled bills are retained for audit and excluded from sales.')+'<section class="panel"><h2>Voided bills - '+bills.length+'</h2>'+(bills.length?'<div class="scroll"><table><thead><tr><th>Bill / Order ID</th><th>Customer</th><th>Table</th><th>Items</th><th>Original amount</th><th>Original payment</th><th>Reason</th><th>Admin</th><th>Voided (India time)</th><th>Details</th></tr></thead><tbody>'+bills.map(b=>'<tr><td>'+esc(orderLabel(b))+'<br><small>'+esc(b.id)+'</small></td><td>'+esc(b.customer)+'</td><td>'+esc(b.table_name)+'</td><td>'+b.lines.map(l=>l.qty+' x '+esc(l.name)).join(', ')+'</td><td>'+money(b.void?.original_amount??b.total)+'</td><td>'+esc(b.void?.original_payment||b.payment)+'</td><td>'+esc(b.void?.reason||'Legacy cancellation - reason unavailable')+'</td><td>'+esc(b.void?.admin_username||'Unavailable')+'</td><td>'+esc(b.void?.voided_at?new Date(b.void.voided_at).toLocaleString('en-IN',{timeZone:'Asia/Kolkata'}):'Unavailable')+'</td><td><button class="secondary" data-detail="'+esc(b.id)+'">Details / Reprint</button></td></tr>').join('')+'</tbody></table></div>':'<p class="muted">No voided bills.</p>')+'</section>';
}
function dashboard(){let all=range(today(),today()).filter(b=>!b.archived), t=all.filter(b=>b.status!=='Cancelled'), cancelled=all.filter(b=>b.status==='Cancelled'), active=S.bills.filter(b=>!b.archived&&!['Served','Cancelled'].includes(b.status)).length;
 return '<div class="page-head"><div><span class="eyebrow">CAFE WORKSPACE</span><h1>Dashboard</h1><p>Your daily cafe overview.</p></div><div class="date-chip">'+icon('Calendar')+' '+datestr(today())+'</div></div>'+
 '<section class="hero"><div><span class="eyebrow">CHILL CHAPTER CAFE</span><h2>Ready for service?</h2><p>Take an order and keep the kitchen moving.</p><button class="primary" data-page="Billing">+ New Bill</button></div></section>'+
 '<div class="section-title"><h2>Sales overview</h2></div><div class="grid four">'+summaryCards()+'</div>'+
 '<div class="section-title"><h2>Today at a glance</h2></div><div class="stats">'+[['Today’s sales',money(sum(t))],['Bills today',t.length],['Online payments',money(sum(t,'Online'))],['Offline payments',money(sum(t,'Offline'))],['Pending',money(sum(t,'Pending'))],['QR orders',t.filter(b=>b.source==='QR_GUEST').length],['Counter orders',t.filter(b=>b.source==='COUNTER').length],['Active kitchen',active],['Cancelled orders',cancelled.length],['Cancelled amount',money(cancelled.reduce((n,b)=>n+b.total,0))]].map(([a,b])=>'<div class="stat"><small>'+a+'</small><strong>'+b+'</strong></div>').join('')+'</div>'+
 '<div class="dash-grid"><section class="panel"><div class="row between"><h2>Recent bills</h2><button class="secondary" data-report="Today">View report</button></div>'+billTable(S.bills.filter(b=>!b.archived&&b.status!=='Cancelled').slice(0,5))+'</section><section class="panel watermark"><h2>Quick actions</h2><p class="muted">'+active+' active kitchen orders</p><div class="quick">'+[['Billing','New Bill'],['Kitchen','Kitchen'],['Menu & Categories','Menu Management'],['Reports','Reports']].map(([p,n])=>'<button class="secondary" data-page="'+esc(p)+'">'+icon(p)+n+'</button>').join('')+'</div></section></div>';
}
function menuImageUrl(value){
 const s=String(value||'').trim();
 if(/^\/(?:static\/)?uploads\/[a-z0-9_-]+\.(?:png|jpe?g|webp)$/i.test(s))return s;
 try{const u=new URL(s);return ['http:','https:'].includes(u.protocol)&&!u.username&&!u.password?s:'';}catch{return '';}
}
function foodImg(i){
 const url=menuImageUrl(i.image);
 return '<div class="food-img"><div class="food-placeholder"><span aria-hidden="true">CC</span><small>'+esc(i.category||'Chill Chapter Cafe')+'</small></div>'+(url?'<img class="menu-photo" src="'+esc(url)+'" alt="" loading="lazy">':'')+'</div>';
}
document.addEventListener('error',e=>{
 if(e.target instanceof HTMLImageElement&&e.target.classList.contains('menu-photo'))e.target.remove();
},true);
function orderLabel(b){return b.display_number||b.id;}
let unpaidNotice=null, seenUnpaid=new Set();
try{seenUnpaid=new Set(JSON.parse(localStorage.getItem('cafeUnpaidSeenV1')||'[]'));}catch{}
function rememberUnpaid(id){
 seenUnpaid.add(id);
 try{localStorage.setItem('cafeUnpaidSeenV1',JSON.stringify([...seenUnpaid].slice(-2000)));}catch{}
}
window.addEventListener('storage',e=>{
 if(e.key!=='cafeUnpaidSeenV1'||!e.newValue)return;
 try{for(const id of JSON.parse(e.newValue))seenUnpaid.add(id);}catch{}
});
function hideUnpaidNotice(){if(unpaidNotice){unpaidNotice.remove();unpaidNotice=null;}}
function syncUnpaidNotice(){
 if(page!=='Kitchen'||$('#shell').hidden)return;
 const pending=(kitchenData||[]).filter(b=>b.payment==='Pending'&&b.status!=='Cancelled');
 if(unpaidNotice&&!pending.some(b=>b.id===unpaidNotice.dataset.orderId))hideUnpaidNotice();
 if(unpaidNotice)return;
 const b=pending.find(x=>!seenUnpaid.has(x.id));if(!b)return;
 rememberUnpaid(b.id);
 unpaidNotice=document.createElement('aside');
 unpaidNotice.className='unpaid-notice';unpaidNotice.dataset.orderId=b.id;
 unpaidNotice.setAttribute('role','region');unpaidNotice.setAttribute('aria-label','Unpaid Bill Received');
 unpaidNotice.innerHTML='<div class="notice-brand"><img src="/static/branding/chill-boy-logo.webp" alt="Chill Chapter Cafe"></div><h2>Unpaid Bill Received</h2><p><b>'+esc(orderLabel(b))+'</b> · '+esc(b.table_name)+'</p><p>Customer: '+esc(b.customer)+'</p><ul>'+b.lines.map(l=>'<li>'+l.qty+' × '+esc(l.name)+'</li>').join('')+'</ul><p><b>Total: '+money(b.total)+'</b> <span class="unpaid-badge">UNPAID</span></p><div class="actions"><button class="primary" data-unpaid-pay="Online">Mark Online</button><button class="secondary" data-unpaid-pay="Offline">Mark Offline</button><button class="secondary" data-unpaid-view>View Order</button><button class="secondary" data-unpaid-close>Close</button></div>';
 document.body.appendChild(unpaidNotice);
}
function finishUnpaidNotice(){hideUnpaidNotice();syncUnpaidNotice();}
function billingParts(){
 $('#chips').innerHTML=[{id:0,name:'All items'},...S.categories.filter(c=>c.is_active)].map(c=>'<button class="chip '+(category===c.id?'selected':'')+'" data-cat="'+c.id+'">'+esc(c.name)+'</button>').join('');
 let items=S.items.filter(i=>i.visible&&S.categories.some(c=>c.id===i.category_id&&c.is_active)&&(!category||i.category_id===category)&&i.name.toLowerCase().includes(query.toLowerCase()));
 $('#menuGrid').innerHTML=items.map(i=>'<article class="menu-card">'+foodImg(i)+'<div class="card-body"><h3>'+esc(i.name)+'</h3><div class="row between"><span class="price">'+money(i.price)+'</span><button class="add" data-add="'+i.id+'">+ Add</button></div></div></article>').join('')||'<p class="empty">No matching items.</p>';
 billParts();
}
function billParts(){
 let lines=Object.entries(cart).map(([id,qty])=>({i:S.items.find(x=>x.id===Number(id)),qty})).filter(x=>x.i);
 let total=lines.reduce((a,x)=>a+x.i.price*x.qty,0);
 $('#billLines').innerHTML=(lines.length?lines.map(({i,qty})=>'<div class="bill-line"><div><b>'+esc(i.name)+'</b><br>'+money(i.price*qty)+'</div><div class="qty"><button data-qty="'+i.id+'" data-delta="-1">−</button>'+qty+'<button data-qty="'+i.id+'" data-delta="1">+</button></div></div>').join(''):'<div class="empty">Add menu items to start a bill.</div>')+
 '<div class="total"><div class="row between"><span>Subtotal</span><span>'+money(total)+'</span></div><div class="row between"><span>Total</span><strong>'+money(total)+'</strong></div></div>';
 document.querySelectorAll('[data-pay]').forEach(b=>b.className=b.dataset.pay===payment?'primary':'secondary');
}
async function saveBill(){
 let customer=$('#customer').value.trim();if(!customer||!Object.keys(cart).length)throw Error('Enter a customer name and add items.');
 let btn=$('[data-save]');btn.disabled=true;
 try{
  const r=await orderApi('/api/bills',{customer,phone:$('#phone').value,table_name:$('#tableName').value,note:$('#note').value,payment,lines:Object.entries(cart).map(([id,qty])=>({id:+id,qty}))});
  lastSavedBill=r;S.bills=[r,...S.bills.filter(b=>b.id!==r.id)];cart={};query='';category=0;payment='Pending';
  clearOrderAttempt('/api/bills');
  render();toast(r.status==='Cancelled'?'This request was already saved and voided.':'Bill '+orderLabel(r)+' saved and sent to kitchen.');
  try{await refresh();}catch(e){toast('Bill saved. Refresh to update the workspace.');}
 }finally{if(btn.isConnected)btn.disabled=false}
}
async function printBill(id){
 const bill=S.bills.find(b=>b.id===id)||(lastSavedBill?.id===id?lastSavedBill:null);
 if(!bill)throw Error('Saved bill not found.');
 const date=new Date(bill.created||bill.time);
 const stamp=Number.isNaN(date.getTime())?'':date.toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'short'});
 const amount=n=>new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',minimumFractionDigits:2}).format(Number(n||0));
 $('#printReceipt').innerHTML='<div class="receipt"><header><img src="/static/branding/chill-boy-print.png" alt="Chill Chapter Cafe logo"><h1>Chill Chapter Cafe</h1><p>'+(bill.status==='Cancelled'?'VOIDED BILL - NOT PAYABLE':'Customer Bill')+'</p></header>'+
 '<div class="receipt-meta"><p>Bill #'+esc(orderLabel(bill))+'</p><p class="receipt-uuid">Order ID: '+esc(bill.id)+'</p><p>'+esc(stamp)+'</p><p>Customer: '+esc(bill.customer)+'</p><p>Table: '+esc(bill.table_name)+'</p><p>Payment: '+esc(bill.payment)+'</p>'+(bill.status==='Cancelled'?'<p>Original payment: '+esc(bill.void?.original_payment||bill.payment)+'</p><p>Void reason: '+esc(bill.void?.reason||'Legacy cancellation')+'</p>':'')+'</div>'+
 '<table><thead><tr><th>Item</th><th>Qty</th><th>Rate</th><th>Amount</th></tr></thead><tbody>'+
 bill.lines.map(l=>'<tr><td>'+esc(l.name)+'</td><td>'+esc(l.qty)+'</td><td>'+esc(amount(l.price))+'</td><td>'+esc(amount(l.subtotal))+'</td></tr>').join('')+
 '</tbody></table><div class="receipt-total"><span>Total</span><strong>'+esc(amount(bill.total))+'</strong></div><footer>Thank you for visiting Chill Chapter Cafe.</footer></div>';
 const logo=$('#printReceipt').querySelector('img');
 if(logo && !logo.complete){
  await new Promise(resolve=>{
   const done=()=>resolve();
   logo.addEventListener('load',done,{once:true});
   logo.addEventListener('error',done,{once:true});
   setTimeout(done,3000);
  });
 }
 window.print();
}
const statuses=['New','Preparing','Ready','Served','Cancelled'];
function kitchenOrder(b){
 const next=b.status==='New'?'Preparing':b.status==='Preparing'?'Ready':b.status==='Ready'?'Served':null;
 return '<article class="order" tabindex="-1" data-kitchen-id="'+esc(b.id)+'"><b>Order '+esc(orderLabel(b))+'</b> '+(b.payment==='Pending'?'<span class="unpaid-badge">UNPAID</span>':'')+
 '<p>'+esc(b.source==='QR_GUEST'?'QR Guest':'Counter')+' · '+esc(b.table_name)+'</p><p>'+esc(b.customer)+'</p><p>'+esc(b.created.slice(0,10))+' '+new Date(b.created).toLocaleTimeString('en-IN',{timeZone:'Asia/Kolkata',hour:'2-digit',minute:'2-digit'})+'</p>'+
 b.lines.map(l=>'<p>'+l.qty+' × '+esc(l.name)+'</p>').join('')+(b.note?'<p>'+esc(b.note)+'</p>':'')+
 '<p><b>'+money(b.total)+'</b> · '+esc(b.payment)+' · '+esc(b.status)+'</p>'+
 (next?'<button class="primary" data-status="'+esc(b.id)+'" data-next="'+next+'">Mark '+next+'</button><button class="secondary" data-void="'+esc(b.id)+'">Void Bill</button>':'')+
 paymentActions(b)+'</article>';
}
function paymentActions(b){
 return b.payment==='Pending'&&b.status!=='Cancelled'?'<button class="secondary" data-payment="'+esc(b.id)+'" data-next="Online">Mark Online</button><button class="secondary" data-payment="'+esc(b.id)+'" data-next="Offline">Mark Offline</button>':'';
}
function kitchen(){
 const orders=(kitchenData||[]).filter(b=>b.status!=='Cancelled');
 const completed=orders.filter(b=>b.payment==='Pending'&&b.status==='Served');
 return head('Kitchen display','Track orders and update payment.')+'<div class="board">'+statuses.slice(0,3).map(status=>{
  const lane=orders.filter(b=>b.status===status);
  return '<section class="lane"><h3>'+status+' · '+lane.length+'</h3>'+lane.map(kitchenOrder).join('')+'</section>';
 }).join('')+'</div>'+(completed.length?'<section class="panel"><h3>Completed orders awaiting payment · '+completed.length+'</h3>'+completed.map(kitchenOrder).join('')+'</section>':'');
}
function unpaidBillsHtml(){
 const bills=S.bills.filter(b=>!b.archived&&b.payment==='Pending'&&b.status!=='Cancelled');
 return '<h2>Unpaid bills · '+bills.length+'</h2>'+(bills.length?bills.map(b=>
 '<article class="order"><b>'+esc(orderLabel(b))+'</b> <span class="unpaid-badge">UNPAID</span><p>'+esc(b.customer)+' · '+esc(b.table_name)+' · '+esc(b.status)+' · '+money(b.total)+'</p>'+
 paymentActions(b)+'<button class="secondary" data-printbill="'+esc(b.id)+'">Print Bill</button>'+voidButton(b)+'</article>').join(''):'<p class="muted">No unpaid bills.</p>');
}
function updateUnpaidBills(){
 const el=$('#unpaidBills');if(el)el.innerHTML=unpaidBillsHtml();const list=$('#billingList');if(list)list.innerHTML=billingListHtml();
}
function menu(){return head('Menu & categories','Manage availability, prices and menu images.')+'<section class="panel"><div class="row between"><h2>Categories</h2><button class="primary" data-editcat="0">+ Category</button></div><div class="chips" style="margin-top:14px">'+S.categories.map(c=>'<button class="chip" data-editcat="'+c.id+'">'+esc(c.name)+' · Edit</button>').join('')+'</div></section><div class="section-title"><h2>Menu items</h2><button class="primary" data-edititem="0">+ Item</button></div><div class="menu-grid">'+S.items.map(i=>'<article class="menu-card">'+foodImg(i)+'<div class="card-body"><h3>'+esc(i.name)+'</h3><p class="muted">'+esc(S.categories.find(c=>c.id===i.category_id)?.name)+' · '+(i.visible?'Available':'Hidden')+'</p><div class="row between"><b class="price">'+money(i.price)+'</b><button class="add" data-edititem="'+i.id+'">Edit</button></div></div></article>').join('')+'</div>'}
function modal(html){$('#modalBody').innerHTML=html;if(!$('#modal').open)$('#modal').showModal()}
function editCat(id){let c=S.categories.find(x=>x.id===id);modal('<form id="catForm"><h2>'+(c?'Edit category':'Add category')+'</h2><label>Category name<input name="name" required value="'+esc(c?.name||'')+'"></label><label><input name="visible" type="checkbox" style="width:auto" '+(!c||c.is_active?'checked':'')+'> Active</label><label>Display order<input name="position" type="number" value="'+(c?.position||0)+'"></label><div class="actions"><button type="submit" class="primary">Save</button>'+(c?'<button type="button" class="danger" data-delcat="'+id+'">Delete unused</button>':'')+'<button type="button" class="secondary" data-close>Cancel</button></div><input type="hidden" name="id" value="'+id+'"></form>')}
function editItem(id){let i=S.items.find(x=>x.id===id);modal('<form id="itemForm"><h2>'+(i?'Edit item':'Add item')+'</h2><label>Name<input name="name" required value="'+esc(i?.name||'')+'"></label><label>Category<select name="category_id">'+S.categories.map(c=>'<option value="'+c.id+'" '+(c.id===i?.category_id?'selected':'')+'>'+esc(c.name)+'</option>').join('')+'</select></label><label>Price (₹)<input name="price" type="number" min="0.01" step="0.01" required value="'+(i?.price||'')+'"></label><label>Image URL (optional)<input name="image_url" type="url" placeholder="https://..." value="'+esc(/^https?:\/\//i.test(i?.image||'')?i.image:'')+'"></label><label>Upload image (optional)<input name="file" type="file" accept="image/png,image/jpeg,image/webp"></label><label><input name="remove_image" type="checkbox" style="width:auto"> Remove existing image</label><label>Display order<input name="position" type="number" value="'+(i?.position||0)+'"></label><label><input name="visible" type="checkbox" style="width:auto" '+(!i||i.visible?'checked':'')+'> Available</label><div class="actions"><button type="submit" class="primary">Save</button>'+(i?'<button type="button" class="danger" data-delitem="'+id+'">Delete or hide</button>':'')+'<button type="button" class="secondary" data-close>Cancel</button></div><input type="hidden" name="id" value="'+id+'"></form>')}
function rangeDates(r){return r==='Today'?[today(),today()]:r==='Week'?[shift(-6),today()]:r==='Month'?[today().slice(0,7)+'-01',today()]:[from||S.bills.at(-1)?.created.slice(0,10)||today(),to||today()]}
function exportLink(a,b,f,label){return '<a class="secondary" href="/api/export?start='+a+'&end='+b+'&format='+f+'">'+label+'</a>'}
function reports(){
 if(!reportData)return head('Reports & summary','Review sales and download your cafe records.')+'<p class="muted">Loading report…</p>';
 let [a,b]=rangeDates(reportRange), bills=reportData?.bills||[], itemTotals={},tableTotals={},daily={};
 bills.filter(x=>x.status!=='Cancelled').forEach(x=>{tableTotals[x.table_name]=(tableTotals[x.table_name]||0)+x.total;let d=x.created.slice(0,10);daily[d]=(daily[d]||0)+x.total;x.lines.forEach(l=>itemTotals[l.name]=(itemTotals[l.name]||0)+l.qty)});
 const list=(obj,fmt)=>Object.entries(obj).sort((x,y)=>y[1]-x[1]).map(([k,v])=>'<div class="bill-line"><span>'+esc(k)+'</span><b>'+fmt(v)+'</b></div>').join('')||'<div class="empty">No data yet.</div>';
 return head('Reports & summary','Review sales and download your cafe records.')+
 '<div class="grid four">'+[['Today','One Day Bills'],['Week','One Week Summary'],['Month','One Month Summary'],['Custom','Whole Bills / Custom Range']].map(([r,n])=>'<button class="summary '+(r===reportRange?'selected':'')+'" data-range="'+r+'"><b>'+n+'</b><small>View report</small></button>').join('')+'</div>'+
 (reportRange==='Custom'?'<form id="rangeForm" class="panel row toolbar"><label>From date<input type="date" name="from" required value="'+a+'"></label><label>To date<input type="date" name="to" required value="'+b+'"></label><button type="submit" class="primary">Apply filter</button><button type="button" class="secondary" data-all>All time</button></form>':'')+
 '<div class="section-title"><h2>'+datestr(a)+' – '+datestr(b)+'</h2></div><div class="stats">'+[['Bills',bills.length],['Total sales',money(sum(bills))],['Online',money(sum(bills,'Online'))],['Offline',money(sum(bills,'Offline'))],['Pending',money(sum(bills,'Pending'))],['QR',bills.filter(b=>b.source==='QR_GUEST').length],['Counter',bills.filter(b=>b.source==='COUNTER').length],['Cancelled orders',reportData.cancelled_count],['Cancelled amount',money(reportData.cancelled_amount)]].map(([k,v])=>'<div class="stat"><small>'+k+'</small><strong>'+v+'</strong></div>').join('')+'</div>'+
 '<div class="actions">'+exportLink(a,b,'csv','CSV')+'</div>'+
 '<div class="dash-grid"><section class="panel"><h2>Most-selling items</h2>'+list(itemTotals,v=>v+' sold')+'</section><section class="panel"><h2>Table-wise sales</h2>'+list(tableTotals,money)+'</section></div>'+
 '<div class="split" style="margin-top:15px"><section class="panel"><h2>Daily sales</h2>'+list(daily,money)+'</section><section class="panel"><h2>Bill list</h2>'+billTable(bills)+'</section></div>';
}
function monthEnd(m){let [y,n]=m.split('-').map(Number);return m+'-'+String(new Date(y,n,0).getDate()).padStart(2,'0')}
let archiveMonth='';
async function downloadBackup(month){
 const start=month+'-01', end=monthEnd(month);
 const r=await fetch('/api/export?'+new URLSearchParams({start,end,format:'csv'}));
 if(!r.ok)throw Error('Backup download failed');
 const token=r.headers.get('X-Backup-Token');
 if(!token)throw Error('Backup verification token missing');
 const blob=await r.blob(), url=URL.createObjectURL(blob);
 const link=document.createElement('a');link.href=url;link.download='chill-chapter-'+month+'.csv';
 document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 backupProof={month,token};toast('Backup downloaded. Verify it before archiving.');
}
function archive(){
 let m=archiveMonth||today().slice(0,7), a=m+'-01',b=monthEnd(m),bs=range(a,b);
 return head('Monthly archive','Download and verify your records before closing a month.')+
 '<section class="panel"><label>Archive month<input id="archiveMonth" type="month" max="'+today().slice(0,7)+'" value="'+m+'"></label><div class="section-title"><h2>Monthly totals</h2></div><div class="stats">'+[['Sales',money(sum(bs))],['Bills',bs.filter(b=>b.status!=='Cancelled').length],['Online',money(sum(bs,'Online'))],['Offline',money(sum(bs,'Offline'))]].map(([k,v])=>'<div class="stat"><small>'+k+'</small><strong>'+v+'</strong></div>').join('')+'</div>'+
 '<div class="actions">'+'<button type="button" class="secondary" data-backup="'+m+'">Download backup</button>'+'</div><div class="actions"><button class="primary" data-archive="'+m+'">Close Month and Archive</button></div><p class="muted">Archived bills remain available in reports. Orders must be served before closing.</p></section>'+
 '<div class="section-title"><h2>Archived months</h2></div><section class="panel">'+(S.archives.length?S.archives.map(x=>'<div class="bill-line">'+esc(x.month)+'</div>').join(''):'<div class="empty">No archived months yet.</div>')+'</section>';
}
function tableOptions(selected){
 return (S.tables||[]).filter(t=>t.is_active).map(t=>'<option value="'+esc(t.name)+'" '+(String(t.name)===String(selected)?'selected':'')+'>'+(t.name==='Parcel'?'Parcel':esc(t.name))+'</option>').join('');
}

function editTable(id){
 let t=(S.tables||[]).find(x=>x.id===id);
 modal('<form id="tableForm"><h2>'+(t?'Edit table':'Add table')+'</h2><label>Table name<input name="name" required value="'+esc(t?.name||'')+'" placeholder="13 or Outdoor"></label><label>Display order<input name="position" type="number" value="'+(t?.position||0)+'"></label><label><input name="is_active" type="checkbox" style="width:auto" '+(!t||t.is_active?'checked':'')+'> Active</label><div class="actions"><button type="submit" class="primary">Save</button>'+(t?'<button type="button" class="danger" data-deltable="'+id+'">Delete</button>':'')+'<button type="button" class="secondary" data-close>Cancel</button></div><input type="hidden" name="id" value="'+id+'"></form>');
}

function tables(){
 return head('Table management','Add, rename, hide and print table QR codes.')+'<div class="section-title"><h2>Tables</h2><button class="primary" data-edittable="0">+ Add table</button></div><div class="grid table-grid">'+(S.tables||[]).map(t=>'<section class="panel table-card"><h2>'+esc(t.name)+'</h2><p class="muted">'+(t.is_active?'Active':'Hidden')+'</p><div class="actions"><button class="secondary" data-edittable="'+t.id+'">Edit</button>'+(t.is_active&&t.name.toLowerCase()!=='parcel'?'<button class="secondary" data-qr="'+t.id+'">QR code</button>':'')+'</div></section>').join('')+'</div>';
}
function billing(){
 return head('Billing counter','Build a bill and send the order to the kitchen.')+
 (lastSavedBill?'<section class="panel saved-bill"><div><b>Bill #'+esc(orderLabel(lastSavedBill))+' saved</b><p class="muted">Sent to kitchen</p></div><button class="primary" data-printbill="'+lastSavedBill.id+'">Print Bill</button>'+voidButton(lastSavedBill)+'</section>':'')+
 '<div class="pos"><section><div class="toolbar row"><input id="search" placeholder="Search menu items." value="'+esc(query)+'"></div><div id="chips" class="chips"></div><div id="menuGrid" class="menu-grid"></div></section><section class="panel bill-panel"><div class="row between"><h2>Current bill</h2><button class="secondary" data-clear>Clear</button></div><label>Customer name<input id="customer" placeholder="Enter name"></label><label>Phone number · optional<input id="phone" type="tel" placeholder="Enter phone"></label><label>Table / Parcel<select id="tableName">'+tableOptions('Parcel')+'</select></label><label>Kitchen note<textarea id="note" rows="2" placeholder="Less spicy, no onions."></textarea></label><div id="billLines"></div><div class="payment"><button data-pay="Online" class="secondary">Online</button><button data-pay="Offline" class="secondary">Offline</button><button data-pay="Pending" class="secondary">Unpaid</button></div><button class="primary full" data-save>Send to Kitchen &amp; Save Bill</button></section></div><section class="panel" id="unpaidBills">'+unpaidBillsHtml()+'</section><section class="panel" id="billingList">'+billingListHtml()+'</section>';
}

async function start(){
 const path=location.pathname;
 if(path==='/order/status'){
   $('#guest').hidden=false;
   let saved=null;try{saved=JSON.parse(sessionStorage.getItem('cafeGuestOrder')||'null');}catch{}
   if(saved)showGuestStatus(saved);else $('#guest').textContent='No guest order is saved in this browser.';
   return;
 }
 if(path==='/order'){await startGuest();return;}
 if(path==='/customer'){$('#customerInfo').hidden=false;return;}
 if(path==='/admin'){
   const status=await api('/api/setup/status');
   const session=await api('/api/session');
   if(session.authenticated){await refresh();$('#shell').hidden=false;render();}
   else {
     $('#auth').hidden=false;
     if(status.setup_required){$('#authTitle').textContent='Create the admin account';$('#authSubmit').textContent='Create account';}
     $('#authForm').dataset.setup=String(status.setup_required);
     $('#authSubmit').type='submit';
   }
   return;
 }
 location.replace('/');
}
document.addEventListener('click',run(async e=>{
 let b=e.target.closest('button');if(!b)return;let d=b.dataset;
 if('unpaidClose' in d){finishUnpaidNotice();return;}
 if('unpaidView' in d){
  const id=unpaidNotice?.dataset.orderId;finishUnpaidNotice();
  const card=[...document.querySelectorAll('[data-kitchen-id]')].find(x=>x.dataset.kitchenId===id);
  if(card){card.scrollIntoView({behavior:'smooth',block:'center'});card.focus();}return;
 }
 if(d.unpaidPay){
  const id=unpaidNotice?.dataset.orderId;if(!id)return;
  b.disabled=true;
  try{await api('/api/payment/'+id,{payment:d.unpaidPay});await refresh();await loadPageData();toast('Payment updated');}
  finally{if(b.isConnected)b.disabled=false;}return;
 }
 if(d.printbill){await refresh();await printBill(d.printbill);return;}
 if(d.detail){await refresh();showBillDetails(d.detail);return;}
 if(d.void){await refresh();showVoidBill(d.void);return;}
 if(d.page)navigate(d.page);
 else if(d.report){reportRange=d.report;from='';to='';navigate('Reports')}
 else if(d.range){reportRange=d.range;from='';to='';reportData=null;render();await loadPageData()}
 else if('all' in d){from=S.bills.at(-1)?.created.slice(0,10)||today();to=today();reportData=null;render();await loadPageData()}
 else if(d.cat!==undefined){category=+d.cat;billingParts()}
 else if(d.add){cart[d.add]=Math.min(99,(cart[d.add]||0)+1);billParts()}
 else if(d.qty){cart[d.qty]+=+d.delta;if(cart[d.qty]<=0)delete cart[d.qty];cart[d.qty]=cart[d.qty]||undefined;if(cart[d.qty]===undefined)delete cart[d.qty];billParts()}
 else if(d.pay){payment=d.pay;billParts()}
 else if('clear' in d){cart={};billingParts()}
 else if('save' in d)await saveBill();
 else if(d.payment){await api('/api/payment/'+d.payment,{payment:d.next});await refresh();await loadPageData();toast('Payment updated')}
 else if(d.status){await api('/api/status/'+d.status,{status:d.next});await refresh();await loadPageData();toast('Order updated')}
 else if(d.editcat!==undefined)editCat(+d.editcat);
 else if(d.edititem!==undefined)editItem(+d.edititem);
 else if(d.qr){let q=await api('/api/tables/'+d.qr+'/qr');showQR(q.url,d.qr);}
 else if(d.edittable!==undefined)editTable(+d.edittable);
 else if(d.deltable){await api('/api/tables',{id:+d.deltable,delete:true});$('#modal').close();await refresh();render();toast('Table deleted')}
 else if(d.delitem){await api('/api/menu',{type:'item',id:+d.delitem,delete:true});$('#modal').close();await refresh();render();toast('Item removed from menu')}
 else if(d.delcat){await api('/api/menu',{type:'category',id:+d.delcat,delete:true});$('#modal').close();await refresh();render();toast('Category deleted')}
 else if('close' in d)$('#modal').close();
 else if(d.backup){await downloadBackup(d.backup);}
 else if(d.archive){if(backupProof?.month!==d.archive)throw Error('Download the monthly backup first.');modal('<form id="archiveForm"><h2>Confirm archive</h2><p class="muted">Please confirm that the monthly backup has been downloaded and verified.</p><label><input type="checkbox" required style="width:auto"> I have verified the backup</label><input type="hidden" name="month" value="'+d.archive+'"><div class="actions"><button type="submit" class="primary">Confirm archive</button><button type="button" class="secondary" data-close>Cancel</button></div></form>')}
}));
document.addEventListener('input',e=>{if(e.target.id==='search'){query=e.target.value;billingParts()}});
document.addEventListener('change',e=>{if(e.target.id==='archiveMonth'&&e.target.value){archiveMonth=e.target.value;render()}});
async function submitForm(f){
 const fd=new FormData(f), d=Object.fromEntries(fd), formId=f.getAttribute("id");
 if(formId==='guestForm'){await placeGuest(d);}
 else if(formId==='authForm'){
  try{await api(f.dataset.setup==='true'?'/api/setup':'/api/login',d);location.href='/admin';}
  catch(e){$('#authError').textContent=e.message;throw e;}
 }
 else if(formId==='voidForm'){
   if(!d.reason.trim())throw Error('A void reason is required.');
   const result=await api('/api/bills/'+encodeURIComponent(d.id)+'/void',{reason:d.reason.trim()});
   if(lastSavedBill?.id===result.id)lastSavedBill=null;
   S.bills=S.bills.map(b=>b.id===result.id?result:b);
   $('#modal').close();toast('Bill '+orderLabel(result)+' voided.');
   await refresh();if(page==='Billing')updateUnpaidBills();else render();await loadPageData();
  }
  else if(formId==='catForm'){
  await api('/api/menu',{type:'category',id:+d.id,name:d.name,visible:!!d.visible,position:+d.position});
  $('#modal').close();await refresh();render();toast('Category saved');
 }
 else if(formId==='itemForm'){
  const old=S.items.find(i=>i.id===+d.id);let image=d.remove_image?'':(d.image_url?.trim()||(!/^https?:\/\//i.test(old?.image||'')?old?.image||'':''));
  if(d.file?.size){const upload=new FormData();upload.append('file',d.file);image=(await api('/api/upload',upload,true)).image;}
  await api('/api/menu',{type:'item',id:+d.id,name:d.name,category_id:+d.category_id,price:+d.price,position:+d.position,visible:!!d.visible,image});
  $('#modal').close();await refresh();render();toast('Item saved');
 }
 else if(formId==='rangeForm'){
  if(d.from>d.to)throw Error('From date must be before to date');
  from=d.from;to=d.to;reportData=null;render();await loadPageData();
 }
 else if(formId==='tableForm'){
  await api('/api/tables',{id:+d.id,name:d.name,position:+d.position,is_active:!!d.is_active});
  $('#modal').close();await refresh();render();toast('Table saved');
 }
 else if(formId==='archiveForm'){
  await api('/api/archive',{month:d.month,verified:true,backup_token:backupProof.token});backupProof=null;$('#modal').close();await refresh();render();toast('Month archived');
 }
}
document.addEventListener('submit',e=>{
 e.preventDefault();const f=e.target;
 if(f.dataset.busy==='true')return;
 f.dataset.busy='true';const buttons=[...f.querySelectorAll('[type=submit],button:not([type])')];
 buttons.forEach(b=>b.disabled=true);
 run(submitForm)(f).finally(()=>{f.dataset.busy='false';buttons.forEach(b=>b.disabled=false);});
});

async function startGuest(){
 const params=new URLSearchParams(location.search);
 const table=params.get('table'), token=params.get('token');
 $('#guest').hidden=false;
 if(!table||!token){$('#guest').textContent='Please scan a valid table QR code.';return;}
 try{
   const data=await api('/api/guest/menu?'+params.toString());
   window.guestData={...data,token,cart:{}};
   guestView();
 }catch(e){$('#guest').textContent=e.message;toast(e.message);}
}
function guestView(){
 const g=window.guestData;
 $('#guest').innerHTML='<header class="guest-header"><img src="/static/branding/chill-boy-logo.webp" alt="Chill Chapter Cafe"><div><h1>Chill Chapter Cafe</h1><p>'+esc(g.table)+'</p></div></header>'+
 '<div class="guest-layout"><section><h2>Menu</h2>'+g.categories.map(c=>'<h3 class="section-title">'+esc(c.name)+'</h3><div class="menu-grid">'+g.items.filter(i=>i.category_id===c.id).map(i=>'<article class="menu-card">'+foodImg(i)+'<div class="card-body"><h3>'+esc(i.name)+'</h3><div class="row between"><b>'+money(i.price)+'</b><button type="button" class="add" data-gadd="'+i.id+'">+ Add</button></div></div></article>').join('')+'</div>').join('')+'</section>'+
 '<form id="guestForm" class="panel"><h2>Your order</h2><label>Name<input name="name" required maxlength="150" autocomplete="given-name"></label><label>Phone (optional)<input name="phone" type="tel" maxlength="30" autocomplete="tel"></label><p class="muted">Table: '+esc(g.table)+'</p><div id="guestLines"></div><button type="submit" class="primary full" id="guestSubmit">Place order</button><p class="muted">Pay at counter</p></form></div>';
 guestLines();
}
function guestLines(){
 const g=window.guestData;
 const lines=Object.entries(g.cart).map(([id,qty])=>({i:g.items.find(i=>i.id===+id),qty}));
 $('#guestLines').innerHTML=lines.map(({i,qty})=>'<div class="bill-line"><span>'+esc(i.name)+' × '+qty+'</span><div class="qty"><button type="button" data-gqty="'+i.id+'" data-delta="-1">−</button><button type="button" data-gqty="'+i.id+'" data-delta="1">+</button></div></div>').join('')+
 '<div class="total">Total '+money(lines.reduce((s,x)=>s+x.i.price*x.qty,0))+'</div>';
}
async function placeGuest(d){
 const g=window.guestData;
 if(!Object.keys(g.cart).length) throw Error('Add at least one item.');
 $('#guestSubmit').disabled=true;
 try{
   const result=await orderApi('/api/guest/orders',{name:d.name,phone:d.phone||null,table_token:g.token,lines:Object.entries(g.cart).map(([id,qty])=>({id:+id,qty}))});
   // Persist the confirmation before clearing its retry key. If storage is
   // unavailable, keep the pending key and show confirmation on this page.
   let saved=false;try{sessionStorage.setItem('cafeGuestOrder',JSON.stringify(result));saved=true;}catch{}
   if(saved)history.replaceState(null,'','/order/status');
   showGuestStatus(result);
   if(saved)clearOrderAttempt('/api/guest/orders');
 }finally{if($('#guestSubmit'))$('#guestSubmit').disabled=false;}
}
function showGuestStatus(result){
 $('#guest').innerHTML='<section class="panel guest-confirm"><img class="welcome-logo" src="/static/branding/chill-boy-logo.webp" alt="Cafe logo"><h2>Order confirmed</h2><p>Order '+esc(result.display_number||result.id)+'</p><p id="guestStatus"></p><button class="secondary" id="refreshStatus">Refresh status</button></section>';
 const refreshStatus=async()=>{
   const s=await api('/api/guest/orders/'+result.id+'?token='+encodeURIComponent(result.session_token));
   $('#guestStatus').textContent=s.status+' · '+s.payment;
 };
 $('#refreshStatus').onclick=run(refreshStatus);
 run(refreshStatus)();
}
document.addEventListener('click',e=>{
 const b=e.target.closest('button');
 if(!b||!window.guestData)return;
 const g=window.guestData;
 if(b.dataset.gadd){const id=b.dataset.gadd;g.cart[id]=Math.min(99,(g.cart[id]||0)+1);guestLines();}
 if(b.dataset.gqty){const id=b.dataset.gqty;g.cart[id]=Math.min(99,(g.cart[id]||0)+Number(b.dataset.delta));if(g.cart[id]<=0)delete g.cart[id];guestLines();}
});
run(start)();

function showQR(url,id){
 const qr=new CafeQRCode(-1,1);qr.addData(url);qr.make();
 const n=qr.getModuleCount(), cells=[];
 for(let r=0;r<n;r++)for(let c=0;c<n;c++)if(qr.isDark(r,c))cells.push('M'+(c+4)+' '+(r+4)+'h1v1h-1z');
 const svg='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+(n+8)+' '+(n+8)+'"><rect width="100%" height="100%" fill="white"/><path d="'+cells.join('')+'" fill="black"/></svg>';
 const blob=new Blob([svg],{type:'image/svg+xml'}), objectURL=URL.createObjectURL(blob);
 modal('<h2>Table QR</h2><img class="qr-image" src="'+objectURL+'" alt="Table QR"><p class="qr-url"><a href="'+esc(url)+'" target="_blank" rel="noopener noreferrer">'+esc(url)+'</a></p><div class="actions"><a class="secondary" href="'+objectURL+'" download="table-'+id+'.svg">Download SVG</a><button class="secondary" id="printQR">Print</button><button class="secondary" data-close>Close</button></div>');
 $('#printQR').onclick=()=>{const w=window.open(objectURL,'_blank');if(w)w.addEventListener('load',()=>w.print());};
 $('#modal').addEventListener('close',()=>URL.revokeObjectURL(objectURL),{once:true});
}

let polling=false;
setInterval(()=>{
 if(polling||$('#shell').hidden||$('#modal').open||!['Dashboard','Kitchen','Billing'].includes(page))return;
 polling=true;
 run(async()=>{
  await refresh();
  if(page==='Kitchen')await loadPageData();else if(page==='Dashboard')render();else if(page==='Billing')updateUnpaidBills();
 })().finally(()=>polling=false);
},15000);


/* Independent frontend logic checks: use the D application JS, not source tests. */
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const { webcrypto } = require('crypto');
const js = fs.readFileSync('app/static/js/app.js','utf8');
const orderCode = js.slice(js.indexOf('// Keep one pending idempotency'),js.indexOf('function toast('));
const startCode = js.slice(js.indexOf('async function start(){'),js.indexOf("document.addEventListener('click',run",js.indexOf('async function start(){')));
const qrCode = fs.readFileSync('app/static/js/qr.js','utf8');
const qrView = js.slice(js.indexOf('function showQR(url,id){'),js.indexOf('let polling=',js.indexOf('function showQR(url,id){')));
const storage = new Map();
const sessionStorage = {getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
const payload={name:'Dummy Customer',phone:'0000000001',table_token:'demo-token',lines:[{id:1,qty:2}]};
const received=[];
let lost=true;
const api=async(path,p)=>{received.push(p.request_id);if(lost){lost=false;throw Error('Response lost after commit')}return {id:p.request_id};};
const build=crypto=>{const ctx=vm.createContext({sessionStorage,crypto,TextEncoder,api});vm.runInContext(orderCode,ctx);return ctx;};
(async()=>{
  for(const crypto of [webcrypto,{getRandomValues:b=>webcrypto.getRandomValues(b)}]){
    storage.clear();received.length=0;lost=true;
    let page=build(crypto);
    await assert.rejects(page.orderApi('/api/guest/orders',payload));
    const pending=storage.get('cafePendingOrder:/api/guest/orders');
    assert(pending&&!pending.includes(payload.name)&&!pending.includes(payload.phone),'pending storage contains raw customer details');
    page=build(crypto); // Simulate a browser reload with same per-tab storage.
    await page.orderApi('/api/guest/orders',payload);
    assert.equal(received.length,2);assert.equal(received[0],received[1]);
    page.clearOrderAttempt('/api/guest/orders');
    await page.orderApi('/api/guest/orders',payload);
    assert.notEqual(received[2],received[1]);
    console.log('PASS: refresh retains retry UUID; confirmed new order gets distinct UUID; '+(crypto.subtle?'HTTPS SHA-256':'LAN fingerprint')+' contains no raw contact details');
  }
  // Use actual start() to exercise route decisions without making network calls.
  for(const [path,authenticated] of [['/admin',false],['/admin',true],['/customer',false],['/order',false]]){
    const elements={'#guest':{hidden:true},'#auth':{hidden:true},'#shell':{hidden:true},'#customerInfo':{hidden:true},'#authTitle':{},'#authSubmit':{},'#authForm':{dataset:{}}};
    let adminReads=0, rendered=false, guest=false;
    const ctx=vm.createContext({location:{pathname:path,replace:()=>{throw Error('Unexpected redirect')}},sessionStorage,$:s=>elements[s],
      api:async p=>{adminReads++;return p==='/api/setup/status'?{setup_required:false}:{authenticated}},refresh:async()=>{},render:()=>{rendered=true},startGuest:async()=>{guest=true}});
    vm.runInContext(startCode,ctx);await ctx.start();
    if(path==='/admin')assert(authenticated?!elements['#shell'].hidden&&rendered:!elements['#auth'].hidden&&elements['#shell'].hidden);
    if(path==='/customer')assert(!elements['#customerInfo'].hidden&&!adminReads);
    if(path==='/order')assert(guest&&!adminReads&&elements['#shell'].hidden);
    console.log('PASS: '+path+' '+(authenticated?'authenticated':'anonymous')+' route behavior');
  }
  // Actual QR encoder and QR dialog code (no browser/printer interaction).
  let modalHtml=''; const window={}; const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const ctx=vm.createContext({window,Blob,URL,esc,modal:x=>{modalHtml=x},$:()=>({addEventListener:()=>{},onclick:null})});
  vm.runInContext(qrCode,ctx);ctx.CafeQRCode=window.CafeQRCode;vm.runInContext(qrView,ctx);
  const url='http://192.168.1.41:8000/order?table_id=1&table=Table+1&token=isolated-signed-token';
  const qr=new ctx.CafeQRCode(-1,1);qr.addData(url);qr.make();const n=qr.getModuleCount();assert(n>=21&&n<=177&&(n-21)%4===0);assert(qr.isDark(0,0));
  ctx.showQR(url,1);assert(modalHtml.includes('href="'+esc(url)+'"')&&modalHtml.includes('table-1.svg')&&modalHtml.includes('qr-image'));
  console.log('PASS: QR encoder produced '+n+'x'+n+' matrix, QR dialog displays complete clickable URL and SVG download');
  // Test actual details/void dialog and receipt generators using an isolated DOM stub.
  const bill={id:'test-uuid',display_number:'CC-20270101-0001',customer:'Test Customer',table_name:'Table 1',payment:'Pending',status:'New',archived:false,total:51,created:'2027-01-01T12:00:00+05:30',lines:[{name:'Coffee',qty:2,price:25.5,subtotal:51}]};
  const receipt={innerHTML:'',querySelector:()=>({complete:true})};let prints=0,dialog='';
  const vc=vm.createContext({S:{bills:[bill]},kitchenData:null,lastSavedBill:null,esc,money:n=>String(n),orderLabel:b=>b.display_number,head:t=>t,modal:x=>dialog=x,$:()=>receipt,window:{print:()=>prints++}});
  vm.runInContext(js.slice(js.indexOf('function voidButton('),js.indexOf('function dashboard()')),vc);
  vm.runInContext(js.slice(js.indexOf('async function printBill('),js.indexOf('const statuses=')),vc);
  vc.showBillDetails(bill.id);assert(dialog.includes('Reprint Bill')&&dialog.includes('Void Bill')&&dialog.includes('Coffee'));
  vc.showVoidBill(bill.id);assert(dialog.includes('Are you sure you want to void this bill?')&&dialog.includes('Duplicate bill')&&dialog.includes(bill.customer)&&dialog.includes(bill.table_name)&&dialog.includes(bill.id)&&dialog.includes('51'));
  console.log('PASS: actual details and confirmation contain bill identity, amount, reason and reprint control');
  await vc.printBill(bill.id);const first=receipt.innerHTML;await vc.printBill(bill.id);assert.equal(prints,2);assert.equal(receipt.innerHTML,first);assert(first.includes('chill-boy-print.png')&&first.includes('Customer Bill')&&first.includes('Coffee')&&first.includes(bill.id));
  assert(fs.readFileSync('app/static/css/app.css','utf8').includes('width:76mm'));
  console.log('PASS: original and reprinted receipt markup identical, 76mm CSS and print branding present');
  bill.status='Cancelled';bill.payment='Cancelled';bill.void={original_amount:51,original_payment:'Pending',reason:'Duplicate bill',admin_username:'test_admin',voided_at:bill.created};
  await vc.printBill(bill.id);assert(receipt.innerHTML.includes('VOIDED BILL - NOT PAYABLE')&&receipt.innerHTML.includes('Duplicate bill')&&!vc.voidButton(bill));assert(vc.voidedBills().includes('test_admin')&&vc.voidedBills().includes('Duplicate bill'));
  console.log('PASS: voided receipt clearly marked, audit list present and repeat action hidden');
  console.log('ALL 10 FRONTEND LOGIC CHECKS PASSED (not a real browser/mobile scan)');
})().catch(e=>{console.error(e);process.exitCode=1;});

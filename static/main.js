const $ = id => document.getElementById(id);
let currentPayPlate = '';
const fmt = d => d ? new Date(d).toLocaleString('zh-TW', {hour12:false}) : '—';
const norm = s => s.trim().toUpperCase().replace(/\s+/g, '');
async function api(path, opts={}) {
  const res = await fetch(path, {headers:{'Content-Type':'application/json'}, ...opts});
  let body; try {body=await res.json();} catch {throw Error('伺服器回應格式錯誤');}
  if (!res.ok) throw Error(body.error || '操作失敗');
  return body;
}
let toastTimer;
function notify(message, error=false){const t=$('toast');t.textContent=message;t.className=error?'show error':'show';clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.className='',3600);}
async function refreshStatus(){try{const d=await api('/api/status');$('capacity').textContent=d.capacity;$('occupied').textContent=d.occupied;$('available').textContent=d.available;$('spaceText').textContent=d.available===0?'車位已滿':'尚有空位';$('entryBtn').disabled=d.available===0;}catch(e){notify(e.message,true)}}
function page(id){document.querySelectorAll('.view').forEach(v=>v.classList.toggle('active',v.id===id));document.querySelectorAll('.navitem').forEach(b=>b.classList.toggle('selected',b.dataset.page===id));if(id==='adminView')loadRecords();}
function requestBody(plate){return {method:'POST',body:JSON.stringify({plate:norm(plate)})}}
async function entry(){try{const d=await api('/api/entry',requestBody($('entryPlate').value));notify(`${d.record.plate} 入場成功`);$('entryPlate').value='';$('photo').value='';$('preview').hidden=true;$('ocrStatus').textContent='';await refreshStatus();}catch(e){notify(e.message,true)}}
async function leave(){try{const d=await api('/api/exit',requestBody($('exitPlate').value));notify(`${d.record.plate} 已成功離場`);$('exitPlate').value='';await refreshStatus();}catch(e){notify(e.message,true)}}
async function lookup(){const p=norm($('payPlate').value);$('payResult').hidden=true;currentPayPlate='';if(!p){notify('請先輸入車牌號碼',true);return;}try{const d=await api('/api/payment/'+encodeURIComponent(p));currentPayPlate=p;$('receiptPlate').textContent=d.plate;$('receiptTime').textContent=fmt(d.entry_time);$('receiptHours').textContent=d.hours_charged+' 小時';$('receiptAmount').textContent='NT$ '+d.amount.toLocaleString();$('payBtn').hidden=d.paid;$('paidNote').hidden=!d.paid;$('payResult').hidden=false;}catch(e){notify(e.message,true)}}
async function pay(){try{const d=await api('/api/payment',requestBody(currentPayPlate));notify(`${d.record.plate} 已繳費 NT$ ${d.record.amount}`);await lookup();}catch(e){notify(e.message,true)}}
function td(txt){const e=document.createElement('td');e.textContent=txt??'—';return e;}
async function addHours(recordId, hours){
  try {
    const d = await api(`/api/records/${recordId}/add-hours`, {method:'POST',body:JSON.stringify({hours})});
    notify(`${d.record.plate}：${d.message}，目前計費 ${d.record.hours_charged} 小時`);
    await loadRecords();
    if(currentPayPlate===d.record.plate && !$('payResult').hidden) await lookup();
  } catch(e) { notify(e.message,true); }
}
async function loadRecords(){
  try {
    const data=await api('/api/records');
    const body=$('recordBody');body.replaceChildren();
    $('recordCount').textContent=`共 ${data.records.length} 筆`;
    if(!data.records.length){const tr=document.createElement('tr'),cell=td('尚無停車紀錄');cell.colSpan=10;cell.className='empty';tr.append(cell);body.append(tr);return;}
    for(const r of [...data.records].reverse()){
      const tr=document.createElement('tr');
      tr.append(td(r.id),td(r.plate),td(fmt(r.entry_time)));
      const status=td(r.paid?'已繳費':'未繳費');status.className=r.paid?'status-ok':'status-pending';
      tr.append(status,td(r.hours_charged==null?'—':r.hours_charged+' 小時'),td((r.extra_hours||0)+' h'));
      const actions=td('');
      if(!r.paid && r.exit_time===null){
        for(const hours of [0.25,0.5,1]){
          const btn=document.createElement('button');btn.type='button';btn.className='hour-add-btn';
          btn.textContent=`+${hours}h`;btn.addEventListener('click',()=>addHours(r.id,hours));actions.append(btn);
        }
      } else actions.textContent='不可修改';
      tr.append(actions,td(r.amount==null?'—':'NT$ '+r.amount),td(fmt(r.payment_time)),td(fmt(r.exit_time)));
      body.append(tr);
    }
  }catch(e){notify(e.message,true)}
}
async function recognize(file){if(!file)return;const preview=$('preview');preview.src=URL.createObjectURL(file);preview.hidden=false;$('ocrStatus').textContent='辨識中，請稍候…';try{if(!window.Tesseract){const s=document.createElement('script');s.src='https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js';await new Promise((resolve,reject)=>{s.onload=resolve;s.onerror=reject;document.head.append(s);});}const result=await Tesseract.recognize(file,'eng');const all=(result.data.text||'').toUpperCase().replace(/[^A-Z0-9-]/g,' ');const plates=all.match(/[A-Z0-9]{2,4}-?[A-Z0-9]{3,5}/g)||[];if(plates.length){$('entryPlate').value=plates[0];$('ocrStatus').textContent='✓ 已辨識，請確認車牌是否正確';}else{$('ocrStatus').textContent='無法辨識車牌，請手動輸入';}}catch(e){$('ocrStatus').textContent='辨識服務無法使用，請改用手動輸入';}}
document.querySelectorAll('[data-page]').forEach(b=>b.addEventListener('click',()=>page(b.dataset.page)));
$('manageOpen').onclick=()=>page('adminView');$('goPayFromExit').onclick=()=>{$('payPlate').value=norm($('exitPlate').value);page('paymentView');};$('entryBtn').onclick=entry;$('exitBtn').onclick=leave;$('lookupBtn').onclick=lookup;$('payBtn').onclick=pay;$('refreshBtn').onclick=loadRecords;$('photo').onchange=e=>recognize(e.target.files[0]);
for (const id of ['entryPlate','exitPlate','payPlate']) $(id).addEventListener('keydown', e=>{if(e.key==='Enter'){({entryPlate:entry,exitPlate:leave,payPlate:lookup})[id]();}});
function clock(){ $('clock').textContent=new Date().toLocaleString('zh-TW',{hour12:false});}clock();setInterval(clock,1000);refreshStatus();setInterval(refreshStatus,15000);

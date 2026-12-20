'use strict';
const $ = id => document.getElementById(id);
const money = n => 'NT$ ' + n.toLocaleString('zh-TW');
const space = n => n ? 'A' + String(n).padStart(2, '0') : '—';
const fmt = date => date ? new Date(date).toLocaleString('sv-SE') : '—';
const key = s => s.normalize('NFKC').toUpperCase().replace(/[\s-]/g, '');
const statusOf = r => r.exit_time ? '已出場' : r.paid ? '已預繳' : '未繳費';
const duration = n => [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60]
  .map(v => String(v).padStart(2, '0')).join(':');
let lane = 'entry', currentPage = 'gates', records = [], filtered = [];
let quote, action, photoId = 0, previewUrl, refreshId = 0;

async function api(url, data) {
  let options = {};
  if (data instanceof FormData) options = {method:'POST', body:data};
  else if (data) options = {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)};
  const res = await fetch('/api/' + url, options);
  if (!res.headers.get('content-type')?.includes('application/json')) throw Error('無法讀取資料，請檢查伺服器');
  const result = await res.json();
  if (!res.ok) throw Error(result.error || '操作失敗');
  return result;
}

function message(id, text, kind = '') {
  $(id).textContent = text;
  $(id).className = kind;
}

function showPage(id) {
  currentPage = id;
  const pages = {gates:'停車場總覽', payment:'停車繳費', records:'資料管理'};
  for (const p in pages) $(p).hidden = p !== id;
  $('title').textContent = pages[id];
  document.querySelectorAll('[data-page]').forEach(b => b.classList.toggle('selected', b.dataset.page === id));
  if (id === 'records') loadRecords();
  refreshStatus();
}

function renderMap(data) {
  const parked = new Map(data.cars.map(r => [r.space, r]));
  const grid = $('spaces');
  grid.replaceChildren();
  for (let first = 1; first <= data.capacity; first += 10) {
    if (first !== 1) {
      const road = document.createElement('div');
      road.className = 'road';
      road.textContent = '→　行車方向　→';
      grid.append(road);
    }
    const row = document.createElement('div');
    row.className = 'bays';
    for (let n = first; n <= Math.min(first + 9, data.capacity); n++) {
      const r = parked.get(n);
      const btn = document.createElement('button');
      btn.disabled = !r;
      btn.title = space(n) + ' ' + (r ? r.plate + ' ' + statusOf(r) : '空位');
      btn.setAttribute('aria-label', btn.title);
      if (r) {
        btn.className = 'used';
        btn.innerHTML = '<svg aria-hidden="true" viewBox="0 0 32 56"><rect x="2" y="1" width="28" height="54" rx="9" fill="white"/><path fill="#234677" d="M5 14Q16 10 27 14L24 22H8zM5 42l3-7h16l3 7q-11 4-22 0M5 18l2 5v11l-2 5zm22 0-2 5v11l2 5z"/><path stroke="#ff8663" stroke-width="3" d="M6 51h5m10 0h5"/></svg>';
        btn.onclick = () => lookup(r.plate, 'details');
      }
      btn.append(space(n));
      row.append(btn);
    }
    grid.append(row);
  }
  $('mapHint').textContent = data.available ? '點選使用中的車位可查看明細' : '車位已滿，請先辦理出場';
}

async function refreshStatus() {
  const id = ++refreshId;
  try {
    const d = await api('status');
    if (id !== refreshId) return;
    for (const k of ['available', 'occupied', 'capacity']) $(k).textContent = d[k];
    $('usage').textContent = Math.round(d.occupied / d.capacity * 100);
    $('progress').style.width = $('usage').textContent + '%';
    $('revenue').textContent = d.revenue.toLocaleString('zh-TW');
    message('connection', '系統已連線', 'online');
    renderMap(d);
  } catch {
    message('connection', '連線異常', 'error');
  }
}

function clearPhoto() {
  photoId++;
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  $('photo').value = '';
  $('preview').hidden = true;
  $('upload').querySelector('svg').removeAttribute('hidden');
  $('uploadLabel').textContent = '選擇車牌照片';
  $('submitPlate').disabled = false;
  $('plate').readOnly = false;
  message('ocrStatus', '支援 JPG、PNG、WebP，也可直接輸入車牌');
}

function selectLane(id) {
  lane = id;
  const entering = id === 'entry';
  $('entryTab').setAttribute('aria-pressed', entering);
  $('exitTab').setAttribute('aria-pressed', !entering);
  $('submitPlate').textContent = entering ? '確認車輛入場' : '查詢並辦理出場';
  $('plate').value = '';
  clearPhoto();
  message('feedback', entering ? '入場後自動分配空車位' : '出場時可直接結算，已預繳者免再付費');
}

async function recognize(file) {
  if (!file) return;
  clearPhoto();
  const id = photoId;
  $('plate').value = '';
  message('feedback', '');
  $('preview').src = previewUrl = URL.createObjectURL(file);
  $('preview').hidden = false;
  $('upload').querySelector('svg').setAttribute('hidden', '');
  $('uploadLabel').textContent = '更換照片';
  $('plate').readOnly = true;
  $('submitPlate').disabled = true;
  message('ocrStatus', '正在本機辨識車牌…');
  const form = new FormData();
  form.append('photo', file, 'plate');
  try {
    const result = await api('recognize', form);
    if (id !== photoId) return;
    $('plate').value = result.plate;
    message('ocrStatus', '辨識完成，請核對下方車牌號碼', 'ok');
  } catch (e) {
    if (id === photoId) message('ocrStatus', e.message, 'error');
  } finally {
    if (id === photoId) {
      $('plate').readOnly = false;
      $('submitPlate').disabled = false;
    }
  }
}

// 範例也走照片辨識 API，畫面上的車牌與辨識結果可互相核對。
function samplePlate() {
  const id = photoId;
  const canvas = document.createElement('canvas');
  canvas.width = 480;
  canvas.height = 160;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = '#fff';
  ctx.fillRect(0, 0, 480, 160);
  ctx.strokeStyle = '#202934';
  ctx.lineWidth = 6;
  ctx.strokeRect(6, 6, 468, 148);
  ctx.font = 'bold 86px Arial';
  ctx.fillStyle = 'black';
  ctx.textAlign = 'center';
  ctx.fillText('ABC-1234', 240, 110);
  canvas.toBlob(file => { if (id === photoId) recognize(file); });
}

async function submitPlate(event) {
  event.preventDefault();
  if ($('submitPlate').disabled) return;
  const plate = $('plate').value.trim();
  if (!plate) return message('feedback', '請輸入車牌', 'error');
  $('submitPlate').disabled = true;
  try {
    if (lane === 'exit') return await lookup(plate, 'exit');
    const {record} = await api('entry', {plate});
    selectLane('entry');
    message('feedback', record.plate + ' 入場成功，請停至 ' + space(record.space), 'ok');
  } catch (e) {
    message('feedback', e.message, 'error');
  } finally {
    $('submitPlate').disabled = false;
    refreshStatus();
  }
}

async function lookup(plate, mode) {
  try {
    const bill = await api('payment/' + encodeURIComponent(plate.trim()));
    showBill(bill, mode);
  } catch (e) {
    const text = mode === 'exit' && e.message.includes('查無') ? '車牌不在場內，禁止出場' : e.message;
    message(mode === 'pay' ? 'payMsg' : 'feedback', text, 'error');
  }
}

function showBill(r, mode, collected = 0) {
  quote = r;
  action = mode;
  const done = mode === 'done', details = mode === 'details';
  $('billTitle').textContent = {pay:'預繳明細',exit:'確認出場結算',details:'停車明細',done:r.exit_time?'出場成功':'預繳完成'}[mode];
  $('billPlate').textContent = r.plate + '  ·  ' + space(r.space);
  $('lines').replaceChildren();
  function line(label, value) {
    const row = document.createElement('div'), b = document.createElement('b');
    row.className = 'between';
    b.textContent = value;
    row.append(label, b);
    $('lines').append(row);
  }
  line('入場時間', fmt(r.entry_time));
  if (r.exit_time) line('出場時間', fmt(r.exit_time));
  if (r.paid) line('繳費時間', fmt(r.payment_time));
  line('實際停留', duration(r.duration_seconds));
  if (r.extra_hours) line('另加模擬時間', r.extra_hours * 60 + ' 分鐘');
  line('計費時間', duration(r.billing_seconds) + ' → ' + r.hours_charged + ' 小時');
  if (r.paid) line('已繳金額', money(r.amount));
  $('adjust').hidden = !details || r.paid;
  $('dueLabel').textContent = done ? '本次實收' : r.paid ? '尚需支付' : details ? '預估費用' : '應繳金額';
  $('due').textContent = money(done ? collected : r.paid ? 0 : r.amount);
  const note = done ? (r.exit_time ? '車位已釋出，歡迎再次光臨。' : '出場時請再次核對車牌。')
    : r.paid ? '已預繳，出場免再付費。' : '計費時間四捨五入至整點，最低計費 1 小時。';
  message('billMsg', note, r.paid ? 'ok' : '');
  $('confirm').textContent = done || (mode === 'pay' && r.paid) ? '完成'
    : details ? (r.exit_time ? '關閉' : '帶入出場車道')
    : mode === 'pay' ? '確認預繳' : r.paid ? '確認出場' : '模擬付款並出場';
  if (!$('bill').open) $('bill').showModal();
}

async function confirmBill() {
  const {id, plate, paid, amount} = quote;
  if (action === 'done' || quote.exit_time || (action === 'pay' && paid)) return $('bill').close();
  if (action === 'details') {
    $('bill').close();
    selectLane('exit');
    $('plate').value = plate;
    return showPage('gates');
  }
  $('confirm').disabled = true;
  try {
    const exiting = action === 'exit';
    const result = await api(exiting ? 'exit' : 'payment', {id, plate, paid, amount});
    if (exiting) {
      selectLane('exit');
      message('feedback', plate + ' 已出場，本次實收 ' + money(result.collected), 'ok');
    } else {
      $('payPlate').value = '';
      message('payMsg', plate + ' 預繳完成', 'ok');
    }
    showBill(result.record, 'done', result.collected);
    refreshStatus();
  } catch (e) {
    message('billMsg', e.message, 'error');
  } finally {
    $('confirm').disabled = false;
  }
}

async function addHours(hours) {
  try {
    const result = await api('records/' + quote.id + '/add-hours', {hours});
    showBill(result.record, 'details');
    refreshStatus();
    if (currentPage === 'records') loadRecords();
  } catch (e) { message('billMsg', e.message, 'error'); }
}

async function loadRecords() {
  try {
    records = (await api('records')).records.reverse();
    renderRecords();
  } catch (e) { message('count', e.message, 'error'); }
}

function renderRecords() {
  const filter = $('filter').value, search = key($('search').value);
  filtered = records.filter(r => key(r.plate).includes(search) && (!filter || filter === statusOf(r)));
  $('rows').replaceChildren();
  message('count', filtered.length + ' 筆');
  $('export').disabled = !filtered.length;
  if (!filtered.length) {
    const cell = $('rows').insertRow().insertCell();
    cell.colSpan = 9;
    cell.textContent = '沒有符合條件的停車紀錄';
  }
  for (const r of filtered) {
    const row = $('rows').insertRow();
    for (const val of [space(r.space),r.plate,fmt(r.entry_time),statusOf(r),r.hours_charged+' 小時',
                       money(r.amount),fmt(r.payment_time),fmt(r.exit_time)]) row.insertCell().textContent = val;
    const btn = document.createElement('button');
    btn.textContent = '明細';
    btn.className = 'link';
    btn.onclick = () => showBill(r, 'details');
    row.insertCell().append(btn);
  }
}

function exportCSV() {
  const rows = [['紀錄編號','車位','車牌','狀態','入場時間','繳費時間','出場時間','實際停留秒數','模擬分鐘','計費小時','金額 NT$']];
  for (const r of filtered) rows.push([r.id,space(r.space),r.plate,statusOf(r),fmt(r.entry_time),fmt(r.payment_time),
                                      fmt(r.exit_time),r.duration_seconds,r.extra_hours*60,r.hours_charged,r.amount]);
  const quoteCell = value => '"' + String(value).replace(/^[=+@-]/, "'$&").replace(/"/g, '""') + '"';
  const csv = rows.map(row => row.map(quoteCell).join(',')).join('\r\n');
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob(['\uFEFF',csv], {type:'text/csv;charset=utf-8'}));
  link.download = 'ParkFlow.csv';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

document.querySelectorAll('[data-page]').forEach(b => b.onclick = () => showPage(b.dataset.page));
document.querySelectorAll('[data-hours]').forEach(b => b.onclick = () => addHours(Number(b.dataset.hours)));
$('entryTab').onclick = () => selectLane('entry');
$('exitTab').onclick = () => selectLane('exit');
$('upload').onclick = () => $('photo').click();
$('photo').onchange = e => recognize(e.target.files[0]);
$('sample').onclick = samplePlate;
$('vehicleForm').onsubmit = submitPlate;
$('payForm').onsubmit = e => {e.preventDefault(); lookup($('payPlate').value, 'pay');};
$('close').onclick = () => $('bill').close();
$('confirm').onclick = confirmBill;
$('history').onclick = () => showPage('records');
$('refresh').onclick = () => {loadRecords(); refreshStatus();};
$('search').oninput = $('filter').onchange = renderRecords;
$('export').onclick = exportCSV;
const tick = () => $('time').textContent = new Date().toLocaleTimeString('sv-SE');
tick();
setInterval(tick, 1000);
refreshStatus();
setInterval(refreshStatus, 15000);

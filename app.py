from flask import Flask, render_template, request, jsonify
from pathlib import Path
from datetime import datetime
from threading import RLock
import json, math, re, os

app = Flask(__name__)
DATA = Path(__file__).with_name('parking.json')
LOCK = RLock()
CAPACITY = 20
RATE = 90

def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')

def normalize(plate):
    return re.sub(r'\s+', '', str(plate or '')).upper()

def load():
    if not DATA.exists():
        return {'capacity': CAPACITY, 'records': []}
    with DATA.open('r', encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data.get('records'), list):
        raise ValueError('JSON 格式錯誤')
    return data

def save(data):
    temp = DATA.with_suffix('.tmp')
    with temp.open('w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, DATA)

def active(data):
    return [r for r in data['records'] if r['exit_time'] is None]

def amount(record):
    entered = datetime.fromisoformat(record['entry_time'])
    end = datetime.fromisoformat(record['payment_time'] or now())
    hours = max(0, (end - entered).total_seconds() / 3600) + float(record.get('extra_hours', 0))
    # 四捨五入至整數小時 (0.5 以上進位)；最低計費一小時
    return max(1, math.floor(hours + .5)), round(hours, 3)

def response_error(message, code=400):
    return jsonify({'error': message}), code

@app.route('/')
def index():
    return render_template('index.html')

@app.get('/api/status')
def status():
    with LOCK:
        data = load()
        count = len(active(data))
        return jsonify({'capacity': data['capacity'], 'occupied': count, 'available': max(0, data['capacity'] - count)})

@app.post('/api/entry')
def entry():
    plate = normalize((request.get_json(silent=True) or {}).get('plate'))
    if not re.fullmatch(r'[A-Z0-9-]{4,12}', plate):
        return response_error('車牌格式不正確，請輸入 4～12 個英數字或連字號')
    with LOCK:
        data = load()
        if len(active(data)) >= data['capacity']:
            return response_error('車位已滿，禁止入場', 409)
        if any(r['plate'] == plate for r in active(data)):
            return response_error('此車牌目前已在停車場內', 409)
        record = {'id': max((r.get('id', 0) for r in data['records']), default=0) + 1,
                  'plate': plate, 'entry_time': now(), 'payment_time': None,
                  'paid': False, 'hours_charged': None, 'amount': None, 'extra_hours': 0, 'exit_time': None}
        data['records'].append(record)
        save(data)
        return jsonify({'message': '入場成功', 'record': record}), 201

@app.get('/api/payment/<plate>')
def lookup_payment(plate):
    plate = normalize(plate)
    with LOCK:
        data = load()
        record = next((r for r in reversed(data['records']) if r['plate'] == plate and r['exit_time'] is None), None)
        if not record:
            return response_error('查無此車牌的場內紀錄', 404)
        hours, real_hours = amount(record)
        return jsonify({'plate': plate, 'entry_time': record['entry_time'], 'paid': record['paid'],
                        'hours_actual': real_hours, 'hours_charged': record['hours_charged'] if record['paid'] else hours,
                        'amount': record['amount'] if record['paid'] else hours * RATE,
                        'payment_time': record['payment_time']})

@app.post('/api/payment')
def pay():
    plate = normalize((request.get_json(silent=True) or {}).get('plate'))
    with LOCK:
        data = load()
        record = next((r for r in reversed(data['records']) if r['plate'] == plate and r['exit_time'] is None), None)
        if not record:
            return response_error('查無此車牌的場內紀錄', 404)
        if record['paid']:
            return response_error('此車牌已完成繳費', 409)
        hours, _ = amount(record)
        record.update({'paid': True, 'payment_time': now(), 'hours_charged': hours, 'amount': hours * RATE})
        save(data)
        return jsonify({'message': '繳費完成', 'record': record})

@app.post('/api/exit')
def leave():
    plate = normalize((request.get_json(silent=True) or {}).get('plate'))
    with LOCK:
        data = load()
        record = next((r for r in reversed(data['records']) if r['plate'] == plate and r['exit_time'] is None), None)
        if not record:
            return response_error('查無此車牌的場內紀錄', 404)
        if not record['paid']:
            return response_error('尚未繳費，請先至繳費頁面完成付款', 409)
        record['exit_time'] = now()
        save(data)
        return jsonify({'message': '離場成功', 'record': record})

@app.post('/api/records/<int:record_id>/add-hours')
def add_hours(record_id):
    payload = request.get_json(silent=True) or {}
    increment = payload.get('hours')
    # 僅接受指定的數值，不接受任意調整
    if type(increment) not in (int, float) or increment not in (0.25, 0.5, 1):
        return response_error('只能增加 0.25、0.5 或 1 小時')
    with LOCK:
        data = load()
        record = next((r for r in data['records'] if r.get('id') == record_id), None)
        if not record:
            return response_error('找不到指定停車紀錄', 404)
        if record['exit_time'] is not None or record['paid']:
            return response_error('已繳費或已離場的紀錄無法增加時數', 409)
        record['extra_hours'] = round(float(record.get('extra_hours', 0)) + increment, 2)
        charged, actual = amount(record)
        record['hours_charged'] = charged
        record['amount'] = charged * RATE
        save(data)
        return jsonify({'message': f'已增加 {increment:g} 小時', 'record': record, 'hours_actual': actual})

@app.get('/api/records')
def records():
    with LOCK:
        data = load()
        for r in data['records']:
            if not r['paid'] and r['exit_time'] is None:
                hours, _ = amount(r)
                r['hours_charged'] = hours
                r['amount'] = hours * RATE
        return jsonify(data)

if __name__ == '__main__':
    app.run(debug=True, port=5000)

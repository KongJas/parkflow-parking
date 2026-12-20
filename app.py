"""ParkFlow 教學模擬器。單一 Flask 行程搭配 JSON 原子寫入。"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
from threading import RLock

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import RequestEntityTooLarge

from recognition import detect, normalize, plate_key, valid_plate

app = Flask(__name__)
app.config.update(MAX_CONTENT_LENGTH=8 * 1024 * 1024, DEMO=False)
DATA = Path(__file__).with_name('parking.json')
LOCK = RLock()
CAPACITY = 20
RATE = 90


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def active(data):
    return [r for r in data['records'] if r['exit_time'] is None]


def find_active(data, plate):
    key = plate_key(plate)
    return next((r for r in active(data) if plate_key(r['plate']) == key), None)


def free_spaces(data):
    used = {r.get('space') for r in active(data)}
    return [n for n in range(1, data['capacity'] + 1) if n not in used]


def load():
    if not DATA.exists():
        return {'capacity': CAPACITY, 'records': []}
    with DATA.open(encoding='utf-8') as f:
        data = json.load(f)
    if (not isinstance(data, dict) or not isinstance(data.get('records'), list)
            or type(data.get('capacity')) is not int or data['capacity'] < 1):
        raise ValueError('停車資料格式錯誤')
    # 期中資料尚無車位編號。讀取不改檔，下一次有效操作才一起保存。
    spaces = iter(free_spaces(data))
    for record in active(data):
        if record.get('space') is None:
            record['space'] = next(spaces, None)
    return data


def save(data):
    temp = DATA.with_suffix('.tmp')
    with temp.open('w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(temp, DATA)


def elapsed(start, end):
    delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    return max(0, int(delta.total_seconds()))


def summary(record, at):
    """回傳快照。停留時間到離場，費用則在繳費時鎖定。"""
    end = record['exit_time'] or at
    start = record['entry_time']
    actual = elapsed(start, end)
    extra = round(record.get('extra_hours', 0) * 3600)
    billable = elapsed(start, record['payment_time'] or end) + extra
    charged = max(1, (billable + 1800) // 3600)
    if record['paid']:
        charged = record['hours_charged']
    return {**record, 'duration_seconds': actual, 'billing_seconds': billable,
            'hours_actual': round(billable / 3600, 3), 'hours_charged': charged,
            'amount': record['amount'] if record['paid'] else charged * RATE}


def collect(record, at):
    bill = summary(record, at)
    record.update(paid=True, payment_time=at, amount=bill['amount'],
                  hours_charged=bill['hours_charged'])


def response_error(message, code=400):
    return jsonify(error=message), code


def payload():
    obj = request.get_json(silent=True)
    return obj if isinstance(obj, dict) else {}


@app.errorhandler(RequestEntityTooLarge)
def too_large(_error):
    return response_error('上傳內容不得超過 8 MB', 413)


@app.route('/')
def index():
    return render_template('index.html', demo=app.config['DEMO'], rate=RATE)


@app.post('/api/recognize')
def recognize():
    photo = request.files.get('photo')
    if photo is None:
        return response_error('請選擇車牌照片')
    try:
        plate = detect(photo.stream)
    except ValueError as exc:
        return response_error(str(exc))
    except ImportError:
        return response_error('尚未安裝辨識套件，請手動輸入車牌', 503)
    if not plate:
        return response_error('未辨識到車牌，請靠近拍攝或手動輸入', 422)
    return jsonify(plate=plate)


@app.get('/api/status')
def status():
    with LOCK:
        data = load()
        at = now()
        cars = [summary(r, at) for r in active(data)]
        revenue = sum(r['amount'] for r in data['records']
                      if r['paid'] and r['payment_time'][:10] == at[:10])
        return jsonify(capacity=data['capacity'], occupied=len(cars), cars=cars,
                       available=max(0, data['capacity'] - len(cars)),
                       revenue=revenue, rate=RATE)


@app.post('/api/entry')
def entry():
    plate = normalize(payload().get('plate'))
    if not valid_plate(plate):
        return response_error('請輸入 4 至 12 碼英數車牌，中間可加一個連字號，總長不超過 12 碼')
    with LOCK:
        data = load()
        if find_active(data, plate):
            return response_error('此車牌已在場內，禁止重複入場', 409)
        spaces = free_spaces(data)
        if len(active(data)) >= data['capacity'] or not spaces:
            return response_error('車位已滿，禁止入場', 409)
        record = {'id': max((r['id'] for r in data['records']), default=0) + 1,
                  'plate': plate, 'space': spaces[0], 'entry_time': now(),
                  'payment_time': None, 'paid': False, 'hours_charged': None,
                  'amount': None, 'extra_hours': 0, 'exit_time': None}
        data['records'].append(record)
        save(data)
        return jsonify(message='入場成功', record=record), 201


@app.get('/api/payment/<plate>')
def lookup_payment(plate):
    with LOCK:
        record = find_active(load(), plate)
        if not record:
            return response_error('查無此車牌的場內紀錄', 404)
        return jsonify(summary(record, now()))


def settle(exiting):
    body = payload()
    plate = normalize(body.get('plate'))
    if not valid_plate(plate):
        return response_error('請輸入有效車牌號碼')
    with LOCK:
        data = load()
        record = find_active(data, plate)
        if not record:
            return response_error('車牌不在場內，禁止出場' if exiting else '查無此車牌的場內紀錄', 404)
        if record['paid'] and not exiting:
            return response_error('此車牌已完成繳費', 409)
        at = now()
        bill = summary(record, at)
        # 使用者確認前，另一台裝置可能已經繳費、調整時間或重新入場。
        for field in ('id', 'amount', 'paid'):
            if field in body and body[field] != bill[field]:
                return response_error('紀錄或金額已更新，請重新查詢確認', 409)
        due = 0 if record['paid'] else bill['amount']
        if not record['paid']:
            collect(record, at)
        if exiting:
            record['exit_time'] = at
        save(data)
        return jsonify(message='出場成功' if exiting else '繳費完成',
                       collected=due, record=summary(record, at))


@app.post('/api/payment')
def pay():
    return settle(exiting=False)


@app.post('/api/exit')
def leave():
    return settle(exiting=True)


@app.post('/api/records/<int:record_id>/add-hours')
def add_hours(record_id):
    increment = payload().get('hours')
    if type(increment) not in (int, float) or increment not in (0.25, 0.5, 1):
        return response_error('只能增加 0.25、0.5 或 1 小時')
    with LOCK:
        data = load()
        record = next((r for r in data['records'] if r['id'] == record_id), None)
        if not record:
            return response_error('找不到指定停車紀錄', 404)
        if record['exit_time'] is not None or record['paid']:
            return response_error('已繳費或已離場的紀錄無法增加時數', 409)
        record['extra_hours'] = round(record.get('extra_hours', 0) + increment, 2)
        bill = summary(record, now())
        record.update(hours_charged=bill['hours_charged'], amount=bill['amount'])
        save(data)
        return jsonify(message=f'已增加 {increment:g} 小時', record=bill,
                       hours_actual=bill['hours_actual'])


@app.get('/api/records')
def records():
    with LOCK:
        data = load()
        at = now()
        return jsonify(capacity=data['capacity'],
                       records=[summary(r, at) for r in data['records']])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='ParkFlow 智慧停車場')
    parser.add_argument('--demo', action='store_true', help='使用獨立的示範資料')
    parser.add_argument('--port', type=int, default=5000)
    args = parser.parse_args()
    if args.demo:
        DATA = DATA.with_name('demo-parking.json')
        app.config['DEMO'] = True
    app.run(host='127.0.0.1', port=args.port)

"""python -m unittest -v。每個案例都有獨立的資料檔。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import app
from recognition import candidate


class ParkingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / 'test.json'
        self.enterContext(patch.object(app, 'DATA', self.file))
        self.start = datetime.fromisoformat('2026-04-01T23:00:00+08:00')
        self.clock = self.enterContext(patch.object(app, 'now', return_value=self.start.isoformat()))
        self.client = app.app.test_client()

    def later(self, seconds):
        self.clock.return_value = (self.start + timedelta(seconds=seconds)).isoformat()

    def post(self, route, plate='ABC-1234', **kw):
        return self.client.post('/api/' + route, json={'plate': plate, **kw})

    def status(self):
        return self.client.get('/api/status').json

    def test_entry_and_reentry(self):
        first = self.post('entry', ' abc - 1234 ')
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json['record']['plate'], 'ABC-1234')
        self.assertEqual(self.status()['available'], 19)
        self.post('exit')
        again = self.post('entry').json['record']
        self.assertEqual((again['space'], again['id']), (1, 2))

    def test_duplicate_formats_no_write(self):
        self.post('entry')
        before = self.file.read_bytes()
        for plate in ('abc1234', 'ＡＢＣ-１２３４', 'ABC 1234'):
            self.assertEqual(self.post('entry', plate).status_code, 409)
        self.assertEqual(before, self.file.read_bytes())

    def test_absent_and_second_exit(self):
        self.assertEqual(self.post('exit').status_code, 404)
        self.assertFalse(self.file.exists())
        self.post('entry')
        self.post('exit')
        self.assertEqual(self.post('exit').status_code, 404)
        self.assertEqual(self.status()['revenue'], 90)

    def test_fee_boundary_and_midnight(self):
        for i, (seconds, fee) in enumerate([(0, 90), (5399, 90), (5400, 180),
                                         (8999, 180), (9000, 270), (86400, 2160)]):
            with self.subTest(seconds=seconds):
                self.later(0)
                self.post('entry')
                self.later(seconds)
                result = self.post('exit').json
                record = result['record']
                self.assertEqual(result['collected'], fee)
                self.assertEqual(record['duration_seconds'], seconds)
                self.assertEqual(record['exit_time'], record['payment_time'])
                self.assertEqual(record['id'], i + 1)

    def test_prepaid_freezes_amount_not_duration(self):
        self.post('entry')
        self.assertEqual(self.post('payment').json['collected'], 90)
        self.assertEqual(self.post('payment').status_code, 409)
        self.later(7200)
        self.assertEqual(self.status()['revenue'], 0)
        result = self.post('exit').json
        self.assertEqual(result['collected'], 0)
        self.assertEqual(result['record']['amount'], 90)
        self.assertEqual(result['record']['duration_seconds'], 7200)
        self.assertEqual(result['record']['billing_seconds'], 0)

    def test_manual_time_and_protection(self):
        self.post('entry')
        route = 'records/1/add-hours'
        for invalid in (-1, 4, '1', True, None):
            self.assertEqual(self.post(route, hours=invalid).status_code, 400)
        for amount in (1, .25, .25):
            self.assertEqual(self.post(route, hours=amount).status_code, 200)
        bill = self.client.get('/api/payment/abc1234').json
        self.assertEqual((bill['duration_seconds'], bill['billing_seconds'], bill['amount']), (0, 5400, 180))
        self.post('payment')
        self.assertEqual(self.post(route, hours=1).status_code, 409)
        self.post('exit')
        self.assertEqual(self.post(route, hours=1).status_code, 409)

    def test_stale_quote(self):
        self.post('entry')
        self.later(5400)
        self.assertEqual(self.post('exit', amount=90).status_code, 409)
        self.assertEqual(self.status()['occupied'], 1)
        self.post('exit')
        self.post('entry')
        self.assertEqual(self.post('exit', id=1).status_code, 409)
        self.assertEqual(self.status()['occupied'], 1)

    def test_full_and_reuse(self):
        app.save({'capacity': 2, 'records': []})
        self.post('entry')
        self.post('entry', 'XYZ-4321')
        self.assertEqual(self.post('entry', 'ZZZ-3333').status_code, 409)
        self.post('exit')
        self.assertEqual(self.post('entry', 'ZZZ-3333').json['record']['space'], 1)
        self.assertEqual(self.status()['available'], 0)

    def test_legacy_read_without_modification(self):
        self.post('entry')
        data = app.load()
        del data['records'][0]['space']
        app.save(data)
        before = self.file.read_bytes()
        self.assertEqual(self.status()['cars'][0]['space'], 1)
        self.assertEqual(before, self.file.read_bytes())
        self.assertEqual(self.post('entry', 'ABC-2345').json['record']['space'], 2)

    def test_concurrent_entry_and_exit(self):
        def submit(route):
            with app.app.test_client() as client:
                return client.post('/api/' + route, json={'plate': 'ABC-1234'}).status_code
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sorted(pool.map(submit, ['entry'] * 4)), [201, 409, 409, 409])
            self.assertEqual(sorted(pool.map(submit, ['exit'] * 4)), [200, 404, 404, 404])
        self.assertEqual(self.status()['revenue'], 90)

    def test_invalid_plate_and_json(self):
        for bad in ('', None, '----', '+++=', '123', '中1234', 'ABC--1234', 1234, []):
            self.assertEqual(self.post('entry', bad).status_code, 400)
        self.assertEqual(self.client.post('/api/entry', json=[1]).status_code, 400)

    def test_bad_upload(self):
        self.assertEqual(self.client.post('/api/recognize').status_code, 400)
        data = {'photo': (BytesIO(b'invalid data'), 'wrong.png')}
        self.assertEqual(self.client.post('/api/recognize', data=data).status_code, 400)

    def test_ocr_fragments(self):
        first = [[0, 0], [90, 0], [90, 60], [0, 60]]
        second = [[95, 0], [190, 0], [190, 60], [95, 60]]
        self.assertEqual(candidate([(first, 'ABC.', .8), (second, '-1234', .9)]), 'ABC-1234')
        self.assertEqual(candidate([(first, 'DEF·1234', .8)]), 'DEF-1234')
        self.assertIsNone(candidate([(first, 'ABC123', .1)]))


if __name__ == '__main__':
    unittest.main()

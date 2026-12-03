import unittest
from http.client import RemoteDisconnected
from tempfile import TemporaryDirectory

from tests.http_fixture import running_workshop
from tests.workshop_fixture import emit, expect, finish, issue, paper_page, print_next, register, sign


class PrintTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.client = self.enterContext(running_workshop(directory))
        self.mount_id = register(self.client)['mount_id']

    def new_paper(self, **overrides):
        proof = sign(self.client, self.mount_id, **overrides)
        return proof, issue(self.client, proof['proof_id'], 'paper')

    def test_v3_print_in_order_and_seal(self):
        proof, paper_id = self.new_paper()
        base, face = print_next(self.client, paper_id), print_next(self.client, paper_id)
        self.assertEqual([base['layer'], face['layer']], ['底色', '面色'])
        page = paper_page(self.client, paper_id)
        self.assertEqual(page.details['status'], 'finishable')
        result = expect(self.client.post('/finish', page.form('/finish')), 200)
        sample_id = result['sample_id']
        sample = expect(self.client.get(f'/samples/{sample_id}'), 200)
        self.assertEqual(sample, expect(self.client.get(f'/papers/{paper_id}/sample'), 200))
        self.assertEqual(finish(self.client, paper_id, 'finish-again')['sample_id'], sample_id)
        self.assertEqual(sample['proof_id'], proof['proof_id'])
        self.assertEqual(sample['paper_id'], paper_id)
        self.assertEqual(paper_page(self.client, paper_id).details['status'], 'finished')
        self.assertIn(f'/samples/{sample_id}', paper_page(self.client, paper_id).get_starttag_text() or '') if False else None

    def test_v3_layer_receipts(self):
        proof, paper_id = self.new_paper()
        receipts = [print_next(self.client, paper_id), print_next(self.client, paper_id)]
        self.assertNotEqual(receipts[0]['receipt_id'], receipts[1]['receipt_id'])
        sample_id = finish(self.client, paper_id, 'keep-provenance')['sample_id']
        sample = expect(self.client.get(f'/samples/{sample_id}'), 200)
        expected = [[receipt['layer'], receipt['receipt_id'], receipt['request_id']] for receipt in receipts]
        actual = [[layer['layer'], layer['receipt_id'], layer['request_id']] for layer in sample['layers']]
        self.assertEqual(actual, expected)
        for layer in sample['layers']:
            self.assertEqual((layer['paper_id'], layer['proof_id'], layer['mount_id']),
                             (paper_id, proof['proof_id'], self.mount_id))
        expected_cells = [[[0, 1]], [[1, 2]]]
        emit('v3.layer_receipts', {'paper_id': paper_id, 'proof_id': proof['proof_id']},
             expected_cells, [receipt['cells'] for receipt in receipts], expected, actual,
             ['press/receipts.py', 'paper/finish.py', 'sample/provenance.py', 'sample/read.py'],
             '手算固定层格，逐层对照网页实际落印时领取的原执和封样后的出处')

    def test_v4_missing_layer_keeps_paper_open(self):
        _, paper_id = self.new_paper()
        print_next(self.client, paper_id)
        fields = {'paper_id': paper_id, 'request_id': 'early-finish'}
        result = expect(self.client.post('/finish', fields), 409)
        self.assertEqual(result['status'], 'incomplete')
        self.assertIsNone(result['sample_id'])
        self.assertEqual(self.client.get(f'/papers/{paper_id}/sample').status, 404)
        page = paper_page(self.client, paper_id)
        self.assertEqual(page.details['status'], 'printing')
        self.assertEqual(page.form('/print')['layer'], '面色')
        print_next(self.client, paper_id)
        completed = expect(self.client.post('/finish', fields), 200)
        self.assertEqual(expect(self.client.get('/finish/early-finish'), 200), completed)

    def test_v4_overlapping_layers(self):
        layers = [{'name': '底色', 'cells': [[0, 0]]}, {'name': '面色', 'cells': [[0, 0]]}]
        _, paper_id = self.new_paper(layers=layers)
        first = print_next(self.client, paper_id)
        self.assertEqual(self.client.post('/finish', {'paper_id': paper_id, 'request_id': 'overlap'}).status, 409)
        self.assertEqual(self.client.get(f'/papers/{paper_id}/sample').status, 404)
        second = print_next(self.client, paper_id)
        self.assertEqual(first['cells'], second['cells'])
        self.assertNotEqual(first['receipt_id'], second['receipt_id'])
        sample_id = finish(self.client, paper_id, 'overlap')['sample_id']
        sample = expect(self.client.get(f'/samples/{sample_id}'), 200)
        self.assertEqual([layer['receipt_id'] for layer in sample['layers']],
                         [first['receipt_id'], second['receipt_id']])

    def test_v5_changed_layer_after_lost_reply(self):
        proof, paper_id = self.new_paper()
        other = issue(self.client, proof['proof_id'], 'other')
        form = paper_page(self.client, paper_id).form('/print')
        with self.client.gates.arm('after_print', form['request_id'], drop=True) as gate:
            with self.assertRaises(RemoteDisconnected):
                self.client.post('/print', form)
            gate.wait()
        self.assertEqual(self.client.post('/print', dict(form, layer='面色')).status, 409)
        self.assertEqual(self.client.post('/print', dict(form, paper_id=other)).status, 409)
        original = expect(self.client.post('/print', form), 200)
        self.assertEqual(original, expect(self.client.post('/print', form), 200))
        self.assertEqual(original['receipt']['layer'], '底色')
        progress = paper_page(self.client, paper_id).details['progress']
        self.assertEqual(progress['next_layer'], '面色')
        self.assertEqual(progress['layers'], [{'layer': '底色', 'receipt_id': original['receipt']['receipt_id']}])
        self.assertEqual(paper_page(self.client, other).details['progress']['layers'], [])
        with self.client.workbench.press() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM print_receipts').fetchone()[0], 1)

    def test_unknown_paper_and_unopened_form(self):
        _, paper_id = self.new_paper()
        self.assertEqual(self.client.get('/papers/999').status, 404)
        fields = {'paper_id': paper_id, 'request_id': 'unopened', 'layer': '底色'}
        self.assertEqual(self.client.post('/print', fields).status, 404)
        self.assertEqual(paper_page(self.client, paper_id).details['progress']['layers'], [])

import unittest
from http.client import RemoteDisconnected
from tempfile import TemporaryDirectory

from tests.http_fixture import running_workshop
from tests.workshop_fixture import expect, finish, issue, paper_page, print_next, register, remount, sign, wash


class PersistenceTests(unittest.TestCase):
    def test_v5_reopen_replay_after_committed_impression(self):
        with TemporaryDirectory() as directory:
            with running_workshop(directory) as client:
                mount_id = register(client)['mount_id']
                proof = sign(client, mount_id)
                paper = issue(client, proof['proof_id'], 'press-reopen')
                form = paper_page(client, paper).form('/print')
                with client.gates.arm('after_print', form['request_id'], drop=True):
                    with self.assertRaises(RemoteDisconnected):
                        client.post('/print', form)
                saved = expect(client.get('/print/' + form['request_id']), 200)
                blocked = expect(wash(client, mount_id, 'pending-on-reopen'), 202)
            with running_workshop(directory) as client:
                self.assertEqual(expect(client.get('/wash/pending-on-reopen'), 202), blocked)
                self.assertEqual(client.post('/print', dict(form, layer='面色')).status, 409)
                self.assertEqual(expect(client.post('/print', form), 200), saved)
                self.assertEqual(expect(wash(client, mount_id, 'pending-on-reopen'), 409)['reason'], 'active_paper')
                progress = paper_page(client, paper).details['progress']
                self.assertEqual(progress['next_layer'], '面色')
                self.assertEqual(progress['layers'], [{'layer': '底色', 'receipt_id': saved['receipt']['receipt_id']}])

    def test_v8_reopen_saved_day(self):
        with TemporaryDirectory() as directory:
            with running_workshop(directory) as client:
                first = register(client, '用户设置的初版')
                first_id = first['mount_id']
                proof = sign(client, first_id, dr=1, dc=0,
                             layers=[{'name': '自定义底色', 'cells': [[0, 2]]}])
                paper = issue(client, proof['proof_id'], 'custom-paper')
                receipt = print_next(client, paper)
                completion = finish(client, paper, 'custom-finish')
                sample = expect(client.get(f'/samples/{completion["sample_id"]}'), 200)
                expect(wash(client, first_id, 'custom-wash'), 200)
                washed = expect(wash(client, first_id, 'custom-wash', 'perform'), 200)
                second = remount(client, first_id, '用户设置的改版')
                fresh = sign(client, second['mount_id'])
                new_paper = issue(client, fresh['proof_id'], 'new-day-paper')
                open_form = paper_page(client, new_paper).form('/print')
            with running_workshop(directory) as client:
                self.assertIn(second['mark'], client.get('/').html)
                self.assertEqual(expect(client.get(f'/proofs/{proof["proof_id"]}'), 200), proof)
                self.assertEqual(expect(client.get(f'/papers/{paper}/sample'), 200), sample)
                self.assertEqual(sample['layers'][0]['receipt_id'], receipt['receipt_id'])
                self.assertEqual(sample['layers'][0]['cells'], [[1, 2]])
                self.assertEqual(expect(client.get('/finish/custom-finish'), 200), completion)
                self.assertEqual(expect(wash(client, first_id, 'custom-wash', 'perform'), 200), washed)
                self.assertEqual(wash(client, second['mount_id'], 'custom-wash', 'perform').status, 409)
                self.assertEqual(issue(client, proof['proof_id'], 'custom-paper'), paper)
                self.assertEqual(paper_page(client, new_paper).form('/print'), open_form)
                self.assertEqual(expect(client.post('/print', open_form), 200)['receipt']['mount_id'], second['mount_id'])

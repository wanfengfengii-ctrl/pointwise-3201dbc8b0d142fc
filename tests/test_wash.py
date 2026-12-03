import unittest
from http.client import RemoteDisconnected
from tempfile import TemporaryDirectory

from tests.http_fixture import running_workshop
from tests.workshop_fixture import expect, finish, issue, paper_page, print_next, register, remount, sign, wash


class WashTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.client = self.enterContext(running_workshop(directory))
        self.mount = register(self.client)
        self.mid = self.mount['mount_id']
        self.proof = sign(self.client, self.mid)

    def paper(self, request_id):
        return issue(self.client, self.proof['proof_id'], request_id)

    def test_v6_active_paper_requires_new_request_after_finish(self):
        paper = self.paper('paper')
        print_next(self.client, paper)
        denied = expect(wash(self.client, self.mid, 'while-active'), 409)
        self.assertEqual((denied['status'], denied['reason']), ('rejected', 'active_paper'))
        self.assertIsNone(denied['permission_id'])
        print_next(self.client, paper)
        finish(self.client, paper, 'done')
        self.assertEqual(expect(wash(self.client, self.mid, 'while-active'), 409), denied)
        granted = expect(wash(self.client, self.mid, 'after-finish'), 200)
        self.assertEqual(granted['status'], 'granted')
        self.assertIsNotNone(granted['permission_id'])

    def test_v6_multiple_papers(self):
        first, second = self.paper('first'), self.paper('second')
        print_next(self.client, first)
        print_next(self.client, second)
        print_next(self.client, first)
        finish(self.client, first, 'finish-first')
        blocked = expect(wash(self.client, self.mid, 'only-one-finished'), 409)
        self.assertEqual(blocked['reason'], 'active_paper')
        self.assertEqual(paper_page(self.client, second).form('/print')['layer'], '面色')
        print_next(self.client, second)
        finish(self.client, second, 'finish-second')
        self.assertEqual(expect(wash(self.client, self.mid, 'both-finished'), 200)['status'], 'granted')

    def test_v6_unverified_report_and_same_mark_trial(self):
        paper = self.paper('main-paper')
        trial_proof = sign(self.client, self.mid, layers=[{'name': '试色', 'cells': [[0, 0]]}])
        trial = issue(self.client, trial_proof['proof_id'], 'trial-paper')
        old_form = paper_page(self.client, paper).form('/print')
        with self.client.gates.arm('after_print', old_form['request_id'], pause=True, drop=True) as gate:
            pending_print = self.client.begin_post('/print', old_form)
            gate.wait()
            pending = expect(wash(self.client, self.mid, 'uncertain'), 202)
            self.assertEqual((pending['status'], pending['reason']), ('pending', 'unverified_report'))
            self.assertIsNone(pending['permission_id'])
            self.assertEqual(expect(self.client.get(f'/mounts/{self.mid}'), 200)['status'], 'mounted')
            self.assertEqual(print_next(self.client, trial)['layer'], '试色')
            finish(self.client, trial, 'trial-done')
            self.assertEqual(expect(wash(self.client, self.mid, 'uncertain'), 202), pending)
            gate.released.set()
            with self.assertRaises(RemoteDisconnected):
                pending_print.result(timeout=10)
        original = expect(self.client.get('/print/' + old_form['request_id']), 200)
        self.assertEqual(expect(self.client.post('/print', old_form), 200), original)
        denied = expect(wash(self.client, self.mid, 'uncertain'), 409)
        self.assertEqual(denied['reason'], 'active_paper')
        self.assertIsNone(denied['permission_id'])
        self.assertEqual(print_next(self.client, paper)['layer'], '面色')
        finish(self.client, paper, 'main-done')
        self.assertEqual(expect(wash(self.client, self.mid, 'safe'), 200)['status'], 'granted')

    def test_v6_replay_wash(self):
        self.assertEqual(wash(self.client, self.mid, 'no-permit', 'perform').status, 409)
        self.assertEqual(self.client.get('/wash/no-permit').status, 404)
        self.assertEqual(self.client.post('/mounts/return', {'mount_id': self.mid, 'mark': 'too early'}).status, 409)
        grant = expect(wash(self.client, self.mid, 'replay-wash'), 200)
        self.assertEqual(grant['status'], 'granted')
        with self.client.gates.arm('after_wash', 'replay-wash', drop=True) as gate:
            with self.assertRaises(RemoteDisconnected):
                wash(self.client, self.mid, 'replay-wash', 'perform')
            gate.wait()
        washed = expect(wash(self.client, self.mid, 'replay-wash', 'perform'), 200)
        self.assertEqual(washed['status'], 'washed')
        self.assertEqual(washed['permission_id'], grant['permission_id'])
        self.assertIsNotNone(washed['wash_id'])
        new = remount(self.client, self.mid, self.mount['mark'])
        self.assertEqual(expect(wash(self.client, self.mid, 'replay-wash', 'perform'), 200), washed)
        self.assertEqual(wash(self.client, new['mount_id'], 'replay-wash').status, 409)
        self.assertEqual(expect(self.client.get('/wash/replay-wash'), 200), washed)

    def test_v7_granted_before_wash(self):
        paper = self.paper('opened')
        form = paper_page(self.client, paper).form('/print')
        grant = expect(wash(self.client, self.mid, 'permit-first'), 200)
        self.assertEqual(grant['status'], 'granted')
        expired = self.client.post('/print', form)
        outcome = expect(expired, 409)
        self.assertIn('已失效', expired.html)
        self.assertEqual(outcome, dict(form, paper_id=paper, status='expired', receipt=None))
        self.assertNotIn('/print', [route for route, _ in expired.page.forms])
        self.assertEqual(expect(self.client.get('/print/' + form['request_id']), 409), outcome)
        self.assertEqual(paper_page(self.client, paper).details['progress']['layers'], [])

    def test_v7_old_form_after_same_mark_remount(self):
        paper = self.paper('old-paper')
        old = paper_page(self.client, paper).form('/print')
        expect(wash(self.client, self.mid, 'wash-old'), 200)
        expect(wash(self.client, self.mid, 'wash-old', 'perform'), 200)
        new = remount(self.client, self.mid, self.mount['mark'])
        self.assertNotEqual(new['mount_id'], self.mid)
        result = expect(self.client.post('/print', old), 409)
        self.assertEqual(result['status'], 'expired')
        self.assertEqual(paper_page(self.client, paper).details['progress']['layers'], [])
        with self.client.workbench.press() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM print_receipts').fetchone()[0], 0)
        fresh_proof = sign(self.client, new['mount_id'])
        fresh_paper = issue(self.client, fresh_proof['proof_id'], 'fresh-paper')
        self.assertEqual(print_next(self.client, fresh_paper)['mount_id'], new['mount_id'])

    def test_v8_same_mark_new_mount_preserves_sample_and_receipt(self):
        paper = self.paper('old-sample')
        form = paper_page(self.client, paper).form('/print')
        original_print = expect(self.client.post('/print', form), 200)
        print_next(self.client, paper)
        sample_id = finish(self.client, paper, 'old-done')['sample_id']
        sample = expect(self.client.get(f'/samples/{sample_id}'), 200)
        expect(wash(self.client, self.mid, 'turnover'), 200)
        expect(wash(self.client, self.mid, 'turnover', 'perform'), 200)
        new = remount(self.client, self.mid, self.mount['mark'])
        new_proof = sign(self.client, new['mount_id'])
        self.assertEqual(new['mark'], self.mount['mark'])
        self.assertNotEqual(new['mount_id'], self.mid)
        self.assertEqual(new_proof['mount_id'], new['mount_id'])
        self.assertEqual(expect(self.client.get(f'/mounts/{self.mid}'), 200)['status'], 'washed')
        self.assertEqual(sample['mount_id'], self.mid)
        self.assertEqual(expect(self.client.get(f'/papers/{paper}/sample'), 200), sample)
        self.assertEqual(expect(self.client.post('/print', form), 200), original_print)

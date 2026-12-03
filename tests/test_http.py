import unittest
from http.client import RemoteDisconnected
from tempfile import TemporaryDirectory

from tests.http_fixture import running_workshop
from tests.workshop_fixture import expect, finish, issue, paper_page, print_next, register, sign, wash


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.client = self.enterContext(running_workshop(directory))
        self.mount_id = register(self.client)['mount_id']
        self.proof = sign(self.client, self.mount_id)
        self.paper = issue(self.client, self.proof['proof_id'], 'delivery-paper')
        self.form = paper_page(self.client, self.paper).form('/print')

    def test_grant_during_paused_delivery_stops_old_form(self):
        with self.client.gates.arm('before_print', self.form['request_id'], pause=True) as gate:
            waiting = self.client.begin_post('/print', self.form)
            gate.wait()
            grant = expect(wash(self.client, self.mount_id, 'while-in-transit'), 200)
            self.assertEqual(grant['status'], 'granted')
            gate.released.set()
            late = expect(waiting.result(timeout=10), 409)
        self.assertEqual(late['status'], 'expired')
        self.assertEqual(paper_page(self.client, self.paper).details['progress']['layers'], [])

    def test_known_delivery_before_impression_holds_wash(self):
        with self.client.gates.arm('before_impression', self.form['request_id'], pause=True) as gate:
            waiting = self.client.begin_post('/print', self.form)
            gate.wait()
            self.assertEqual(paper_page(self.client, self.paper).details['progress']['layers'], [])
            result = expect(wash(self.client, self.mount_id, 'during-impression'), 202)
            self.assertEqual(result['reason'], 'unverified_report')
            gate.released.set()
            self.assertEqual(expect(waiting.result(timeout=10), 200)['receipt']['layer'], '底色')
        self.assertEqual(expect(wash(self.client, self.mount_id, 'during-impression'), 409)['reason'], 'active_paper')

    def test_finish_before_late_start_report_stays_finished(self):
        with self.client.gates.arm('after_print', self.form['request_id'], pause=True) as gate:
            waiting = self.client.begin_post('/print', self.form)
            gate.wait()
            print_next(self.client, self.paper)
            finish(self.client, self.paper, 'finished-before-start-report')
            first = expect(wash(self.client, self.mount_id, 'while-start-reply-paused'), 200)
            self.assertEqual(first['status'], 'granted')
            gate.released.set()
            self.assertEqual(expect(waiting.result(timeout=10), 200)['receipt']['layer'], '底色')
        self.assertEqual(expect(wash(self.client, self.mount_id, 'while-start-reply-paused'), 200), first)
        from screen.reports import read_mount_report
        with self.client.workbench.screen() as db:
            reports = read_mount_report(db, self.mount_id)
        self.assertEqual(reports.active_papers, ())
        self.assertEqual(reports.unverified_papers, ())
        self.assertIsNotNone(reports.papers[0].start_ref)
        self.assertIsNotNone(reports.papers[0].finish_ref)

    def test_lost_finish_is_recoverable_without_new_sample(self):
        print_next(self.client, self.paper)
        print_next(self.client, self.paper)
        form = {'paper_id': self.paper, 'request_id': 'finish-lost'}
        with self.client.gates.arm('after_finish', form['request_id'], drop=True):
            with self.assertRaises(RemoteDisconnected):
                self.client.post('/finish', form)
        saved = expect(self.client.get('/finish/finish-lost'), 200)
        self.assertIsNotNone(saved['sample_id'])
        self.assertEqual(wash(self.client, self.mount_id, 'finish-unreported').status, 409)
        self.assertEqual(expect(self.client.post('/finish', form), 200), saved)
        self.assertEqual(expect(wash(self.client, self.mount_id, 'finish-reported'), 200)['status'], 'granted')

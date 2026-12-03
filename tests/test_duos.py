import unittest
from tempfile import TemporaryDirectory

from tests.http_fixture import running_rig, running_workshop
from tests.workshop_fixture import expect, issue, paper_page, register, sign


def base_print(client, paper_id):
    return expect(client.post('/print', paper_page(client, paper_id).form('/print')), 200)['receipt']


def duo_issue(client, request_id, left, right):
    reply = client.post('/duos', {'request_id': request_id,
                                  'left_paper_id': left, 'right_paper_id': right})
    return expect(reply, 200)


def duo_get(client, duo_id):
    return expect(client.get(f'/duos/{duo_id}'), 200)


class DoublePullTests(unittest.TestCase):
    def setUp(self):
        self.workshop_dir = self.enterContext(TemporaryDirectory())
        self.rig_dir = self.enterContext(TemporaryDirectory())
        self.workshop = self.enterContext(running_workshop(self.workshop_dir))
        self.rig = self.enterContext(running_rig(self.rig_dir))
        self.mount = register(self.workshop)
        self.proof = sign(self.workshop, self.mount['mount_id'])
        self.papers = {name: issue(self.workshop, self.proof['proof_id'], name)
                       for name in ('A', 'B', 'C', 'D')}
        for paper in self.papers.values():
            base_print(self.workshop, paper)

    def duo_for(self, left_name, right_name, request_id, **extra):
        papers = dict(self.papers, **extra)
        return duo_issue(self.workshop, request_id, papers[left_name], papers[right_name])

    def load(self, duo):
        reply = self.rig.post('/rig/jobs', {'ticket': duo['ticket']})
        expect(reply, 200)
        return reply.data['job']

    def rig_action(self, duo, action, request_id):
        return self.rig.post('/rig/actions', {'duo_id': duo['duo_id'],
                                              'request_id': request_id, 'action': action})

    def reconcile(self, duo, handoff):
        return self.workshop.post('/duos/reconcile',
                                  {'duo_id': duo['duo_id'], 'handoff': handoff})

    def handoff_for(self, duo, action='pull', request_id='rig-1'):
        result = expect(self.rig_action(duo, action, request_id), 200)
        return result['handoff']

    def test_duo_pull_then_old_forms_are_blocked_and_finish_works(self):
        old_face = paper_page(self.workshop, self.papers['A']).form('/print')
        self.assertEqual(old_face['layer'], '面色')
        duo = self.duo_for('A', 'B', 'group-AB')
        self.assertEqual(duo['status'], 'pending')
        loaded = self.load(duo)
        self.assertEqual(loaded['status'], 'ready')

        # The old face forms exist but must not be usable while held.
        held_page = paper_page(self.workshop, self.papers['A'])
        self.assertEqual(held_page.details['held_duo']['duo_id'], duo['duo_id'])
        self.assertEqual(self.workshop.post('/print', old_face).status, 409)
        self.assertEqual(self.workshop.get(f"/print/{old_face['request_id']}").status, 409)
        # Another duo with A, or finishing A, is refused.
        self.assertEqual(self.workshop.post('/duos', {'request_id': 'dup-A',
                                                      'left_paper_id': self.papers['A'],
                                                      'right_paper_id': self.papers['C']}).status, 409)
        self.assertEqual(self.workshop.post('/finish',
                                            {'paper_id': self.papers['A'], 'request_id': 'early-finish'}).status, 409)

        handoff = self.handoff_for(duo)
        self.assertEqual(duo_get(self.workshop, duo['duo_id'])['duo']['status'], 'pending')
        reconciled = expect(self.reconcile(duo, handoff), 200)
        self.assertEqual(reconciled['status'], 'pulled')
        self.assertEqual(reconciled['stroke_id'], 1)

        for paper_id in (self.papers['A'], self.papers['B']):
            progress = paper_page(self.workshop, paper_id).details['progress']
            self.assertEqual(progress['next_layer'], None)
            face_receipt = progress['layers'][1]
            self.assertEqual(face_receipt['layer'], '面色')
        # Old forms stay dead even after reconciliation.
        self.assertEqual(self.workshop.post('/print', old_face).status, 409)

        sample_a = expect(self.workshop.post('/finish', {'paper_id': self.papers['B'],
                                                          'request_id': 'finish-B'}), 200)
        sample_b = expect(self.workshop.post('/finish', {'paper_id': self.papers['A'],
                                                          'request_id': 'finish-A'}), 200)
        self.assertNotEqual(sample_a['sample_id'], sample_b['sample_id'])
        sa = expect(self.workshop.get(f"/samples/{sample_a['sample_id']}"), 200)
        sb = expect(self.workshop.get(f"/samples/{sample_b['sample_id']}"), 200)
        for sample, paper_id, slot in ((sb, self.papers['A'], 'left'), (sa, self.papers['B'], 'right')):
            self.assertEqual(sample['paper_id'], paper_id)
            self.assertEqual(sample['duo_id'], duo['duo_id'])
            self.assertEqual(sample['stroke_id'], 1)
            self.assertEqual(sample['slot'], slot)
            self.assertEqual(sample['proof_id'], self.proof['proof_id'])
            base = sample['layers'][0]
            self.assertEqual(base['layer'], '底色')
            self.assertNotEqual(base['receipt_id'], sample['layers'][1]['receipt_id'])
            self.assertEqual(expect(self.workshop.get(f'/papers/{paper_id}/sample'), 200)
                             ['stroke_id'], 1)

    def test_remove_then_papers_can_rejoin(self):
        duo = self.duo_for('A', 'B', 'group-AB')
        loaded = self.load(duo)
        handoff = self.handoff_for(duo, action='remove', request_id='rig-remove')
        self.assertEqual(loaded['status'], 'ready')
        reconciled = expect(self.reconcile(duo, handoff), 200)
        self.assertEqual(reconciled['status'], 'removed')
        self.assertIsNone(reconciled['stroke_id'])
        # After a confirmed remove, A may print face normally and B may join another duo.
        face = paper_page(self.workshop, self.papers['A']).form('/print')
        self.assertEqual(face['layer'], '面色')
        self.assertEqual(expect(self.workshop.post('/print', face), 200)['receipt']['layer'], '面色')
        other = self.duo_for('B', 'C', 'group-BC')
        self.assertEqual(other['status'], 'pending')

    def test_wrong_handoff_and_replays(self):
        ab = self.duo_for('A', 'B', 'group-AB')
        cd = self.duo_for('C', 'D', 'group-CD')
        self.load(ab)
        self.load(cd)
        c_handoff = self.handoff_for(cd, request_id='rig-cd')
        self.assertEqual(self.reconcile(ab, c_handoff).status, 409)
        # The rig accepted one stroke per group, so each group has its own number.
        cd_loaded = self.rig.get(f"/rig/jobs/{cd['duo_id']}")
        self.assertEqual(cd_loaded.data['status'], 'pulled')
        ab_handoff = expect(self.rig_action(ab, 'pull', 'rig-ab'), 200)['handoff']
        self.assertEqual(cd_loaded.data['job']['stroke_id'], 1)
        self.assertEqual(self.rig.get(f"/rig/jobs/{ab['duo_id']}").data['job']['stroke_id'], 2)
        self.assertEqual(expect(self.reconcile(ab, ab_handoff), 200)['stroke_id'], 2)
        # Same request id, same params, re-fetch returns the original result.
        self.assertEqual(expect(self.rig_action(ab, 'pull', 'rig-ab'), 200)['handoff'], ab_handoff)
        # Changed params on a finished rig action is 409.
        self.assertEqual(self.rig_action(ab, 'pull', 'rig-ab-2').status, 409)
        self.assertEqual(self.rig_action(ab, 'remove', 'rig-ab').status, 409)

    def test_device_stroke_count_and_late_handoff(self):
        duo = self.duo_for('A', 'B', 'group-AB')
        self.load(duo)
        first = expect(self.rig_action(duo, 'pull', 'rig-one'), 200)
        self.assertEqual(expect(self.rig_action(duo, 'pull', 'rig-one'), 200), first)
        self.assertEqual(self.rig_action(duo, 'pull', 'rig-two').status, 409)
        strokes = self.rig.workbench.rig._device_state()[1]
        self.assertEqual(len(strokes), 1)

    def test_collection_pages_render(self):
        self.assertEqual(self.workshop.get('/duos').status, 200)
        duo = self.duo_for('A', 'B', 'group-AB')
        self.assertEqual(self.load(duo)['status'], 'ready')
        self.assertEqual(self.workshop.get('/duos').status, 200)
        self.assertEqual(self.rig.get('/').status, 200)
        self.assertEqual(self.rig.get('/rig').status, 200)

    def test_removed_ab_then_cd_pulls_and_late_pieces_do_not_restore(self):
        ab_old_face = paper_page(self.workshop, self.papers['A']).form('/print')
        ab = self.duo_for('A', 'B', 'group-AB')
        cd = self.duo_for('C', 'D', 'group-CD')
        self.load(ab)
        self.load(cd)
        removed = expect(self.rig_action(ab, 'remove', 'rig-ab-remove'), 200)
        self.assertEqual(removed['status'], 'removed')
        # CD pulls while the AB result is still unreported to the workshop.
        cd_result = expect(self.rig_action(cd, 'pull', 'rig-cd-pull'), 200)
        self.assertEqual(cd_result['status'], 'pulled')
        self.assertEqual(duo_get(self.workshop, ab['duo_id'])['duo']['status'], 'pending')
        # A late AB ticket/pull cannot restore real-pull eligibility.
        self.assertEqual(self.rig.post('/rig/jobs', {'ticket': ab['ticket']}).status, 200)
        self.assertEqual(self.rig_action(ab, 'pull', 'rig-ab-late').status, 409)
        self.assertEqual(expect(self.rig.get(f"/rig/jobs/{ab['duo_id']}"), 200)['status'], 'removed')
        # The CD result cannot be booked against AB.
        self.assertEqual(self.reconcile(ab, cd_result['handoff']).status, 409)
        confirmed = expect(self.reconcile(ab, removed['handoff']), 200)
        self.assertEqual(confirmed['status'], 'removed')
        # Now A prints its face on a fresh normal form, and B joins a new duo
        # with a spare paper E that is still waiting for its face.
        a_face = paper_page(self.workshop, self.papers['A']).form('/print')
        expect(self.workshop.post('/print', a_face), 200)
        self.assertEqual(self.workshop.post('/print', ab_old_face).status, 409)
        spare = issue(self.workshop, self.proof['proof_id'], 'spare-E')
        base_print(self.workshop, spare)
        self.assertEqual(self.duo_for('B', 'E', 'group-BE', E=spare)['status'], 'pending')
        # The CD stroke stays a single device stroke.
        self.assertEqual(len(self.rig.workbench.rig._device_state()[1]), 1)

    def test_held_paper_keeps_base_receipt_and_face_forms_frozen(self):
        paper_page(self.workshop, self.papers['A'])  # opens the old face form
        with self.workshop.workbench.press() as db:
            base_request = db.execute(
                'SELECT request_id FROM print_requests WHERE paper_id = ? AND layer = ?',
                (self.papers['A'], '底色')).fetchone()['request_id']
            face_request = db.execute(
                'SELECT request_id FROM print_requests WHERE paper_id = ? AND layer = ?',
                (self.papers['A'], '面色')).fetchone()['request_id']
        duo = self.duo_for('A', 'B', 'group-AB')
        self.assertEqual(duo['status'], 'pending')
        saved = expect(self.workshop.get(f'/print/{base_request}'), 200)
        self.assertEqual(saved['status'], 'printed')
        self.assertEqual(saved['receipt']['layer'], '底色')
        self.assertEqual(self.workshop.get(f'/print/{face_request}').status, 409)
        self.assertEqual(self.workshop.post('/print', {
            'paper_id': self.papers['A'], 'layer': '面色',
            'request_id': face_request}).status, 409)

    def test_rig_job_query_does_not_touch_device(self):
        duo = self.duo_for('A', 'B', 'group-AB')
        self.load(duo)
        before = self.rig.workbench.rig._device_state()
        page = self.rig.get(f"/rig/jobs/{duo['duo_id']}")
        self.assertEqual(page.status, 200)
        self.assertEqual(page.data['status'], 'ready')
        self.assertEqual(page.data['actions'], ['pull', 'remove'])
        self.assertEqual(self.rig.workbench.rig._device_state(), before)

    def test_unknown_ids_and_bad_format(self):
        self.assertEqual(self.workshop.get('/duos/999').status, 404)
        self.assertEqual(self.reconcile({'duo_id': 999}, 'x').status, 404)
        self.assertEqual(self.rig.get('/rig/jobs/999').status, 404)
        self.assertEqual(self.rig_action({'duo_id': 999}, 'pull', 'q').status, 404)
        duo = self.duo_for('A', 'B', 'group-AB')
        self.assertEqual(self.workshop.post('/duos', {
            'request_id': 'bad-format', 'left_paper_id': 'zero', 'right_paper_id': self.papers['A'],
        }).status, 400)
        self.assertEqual(self.rig.post('/rig/jobs', {'ticket': 'not-a-piece'}).status, 400)
        self.assertEqual(self.reconcile(duo, 'not-a-piece').status, 400)
        # A ticket is not a handoff, and vice versa.
        self.assertEqual(self.reconcile(duo, duo['ticket']).status, 400)
        self.assertEqual(self.rig.post('/rig/jobs', {'ticket': 'dp1.abc.def'}).status, 400)

    def test_same_request_same_params_returns_original(self):
        duo = self.duo_for('A', 'B', 'group-AB')
        again = duo_issue(self.workshop, 'group-AB', self.papers['A'], self.papers['B'])
        self.assertEqual(again, duo)
        self.assertEqual(self.workshop.post('/duos', {
            'request_id': 'group-AB', 'left_paper_id': self.papers['B'],
            'right_paper_id': self.papers['A'],
        }).status, 409)
        # A glue ticket from another duo cannot be loaded under this duo id.
        other = self.duo_for('C', 'D', 'group-CD')
        self.assertEqual(self.rig.post('/rig/jobs', {'ticket': other['ticket']}).status, 200)

    def test_duo_requires_two_layer_same_proof_base_done(self):
        single = sign(self.workshop, self.mount['mount_id'],
                      layers=[{'name': '底色', 'cells': [[0, 0]]}])
        lone = issue(self.workshop, single['proof_id'], 'lone')
        base_print(self.workshop, lone)
        reply = self.workshop.post('/duos', {'request_id': 'one-layer',
                                             'left_paper_id': lone,
                                             'right_paper_id': self.papers['A']})
        self.assertEqual(reply.status, 409)
        # A paper without a base receipt cannot be pulled.
        fresh = issue(self.workshop, self.proof['proof_id'], 'fresh')
        self.assertEqual(self.workshop.post('/duos', {
            'request_id': 'fresh-duo', 'left_paper_id': fresh, 'right_paper_id': self.papers['A'],
        }).status, 409)
        self.assertEqual(self.workshop.post('/duos', {
            'request_id': 'self-duo', 'left_paper_id': self.papers['A'],
            'right_paper_id': self.papers['A'],
        }).status, 409)


if __name__ == '__main__':
    unittest.main()

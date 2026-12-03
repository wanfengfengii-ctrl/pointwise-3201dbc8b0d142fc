import unittest
from http.client import RemoteDisconnected
from tempfile import TemporaryDirectory

from tests.http_fixture import running_rig, running_workshop
from tests.workshop_fixture import expect, issue, paper_page, register, sign


def base_print(client, paper_id):
    expect(client.post('/print', paper_page(client, paper_id).form('/print')), 200)


class DuoPersistenceTests(unittest.TestCase):
    def test_reopen_both_sites_and_replay(self):
        with TemporaryDirectory() as workshop_dir, TemporaryDirectory() as rig_dir:
            with running_workshop(workshop_dir) as workshop, running_rig(rig_dir) as rig:
                mount = register(workshop)
                proof = sign(workshop, mount['mount_id'])
                left = issue(workshop, proof['proof_id'], 'left')
                right = issue(workshop, proof['proof_id'], 'right')
                base_print(workshop, left)
                base_print(workshop, right)
                duo = expect(workshop.post('/duos', {
                    'request_id': 'pair', 'left_paper_id': left, 'right_paper_id': right}), 200)
                expect(rig.post('/rig/jobs', {'ticket': duo['ticket']}), 200)
                handoff = expect(rig.post('/rig/actions', {
                    'duo_id': duo['duo_id'], 'request_id': 'rig-pull', 'action': 'pull'}), 200)['handoff']
                handoff_text = handoff
            with running_workshop(workshop_dir) as workshop, running_rig(rig_dir) as rig:
                self.assertEqual(expect(rig.post('/rig/actions', {
                    'duo_id': duo['duo_id'], 'request_id': 'rig-pull', 'action': 'pull'}), 200)['handoff'],
                    handoff_text)
                strokes = rig.workbench.rig._device_state()[1]
                self.assertEqual(len(strokes), 1)
                self.assertEqual(expect(workshop.post('/duos/reconcile', {
                    'duo_id': duo['duo_id'], 'handoff': handoff_text}), 200)['stroke_id'], 1)
                self.assertEqual(expect(workshop.post('/duos/reconcile', {
                    'duo_id': duo['duo_id'], 'handoff': handoff_text}), 200)['stroke_id'], 1)
                samples = []
                for paper in (left, right):
                    completed = expect(workshop.post('/finish', {
                        'paper_id': paper, 'request_id': f'finish-{paper}'}), 200)
                    samples.append(expect(workshop.get(f"/samples/{completed['sample_id']}"), 200))
                self.assertEqual([sample['duo_id'] for sample in samples], [duo['duo_id']] * 2)
                self.assertEqual([sample['stroke_id'] for sample in samples], [1, 1])
                self.assertEqual([sample['slot'] for sample in samples], ['left', 'right'])
                self.assertEqual(len(strokes), 1)

    def test_lost_stroke_reply_still_counts_one_stroke(self):
        with TemporaryDirectory() as workshop_dir, TemporaryDirectory() as rig_dir:
            with running_workshop(workshop_dir) as workshop, running_rig(rig_dir) as rig:
                mount = register(workshop)
                proof = sign(workshop, mount['mount_id'])
                papers = [issue(workshop, proof['proof_id'], f'p{index}') for index in range(2)]
                for paper in papers:
                    base_print(workshop, paper)
                duo = expect(workshop.post('/duos', {
                    'request_id': 'lost', 'left_paper_id': papers[0], 'right_paper_id': papers[1]}), 200)
                expect(rig.post('/rig/jobs', {'ticket': duo['ticket']}), 200)
                # The device stroke commits, then the reply is cut.
                form = {'duo_id': duo['duo_id'], 'request_id': 'lost-run', 'action': 'pull'}
                with rig.gates.arm('after_rig_action', 'lost-run', drop=True):
                    with self.assertRaises(RemoteDisconnected):
                        rig.post('/rig/actions', form)
                self.assertEqual(len(rig.workbench.rig._device_state()[1]), 1)
                # The same request recovers the committed stroke without re-inking.
                recovered = expect(rig.post('/rig/actions', {
                    'duo_id': duo['duo_id'], 'request_id': 'lost-run', 'action': 'pull'}), 200)
                self.assertEqual(len(rig.workbench.rig._device_state()[1]), 1)
                self.assertEqual(recovered['status'], 'pulled')

    def test_device_lost_stroke_reply_recovers_without_double_ink(self):
        drops = {'after_stroke'}

        def delivery(phase, attempt):
            return phase not in drops

        with TemporaryDirectory() as workshop_dir, TemporaryDirectory() as rig_dir:
            with running_workshop(workshop_dir) as workshop:
                mount = register(workshop)
                proof = sign(workshop, mount['mount_id'])
                papers = [issue(workshop, proof['proof_id'], f'q{index}') for index in range(2)]
                for paper in papers:
                    base_print(workshop, paper)
                duo = expect(workshop.post('/duos', {
                    'request_id': 'ink', 'left_paper_id': papers[0], 'right_paper_id': papers[1]}), 200)
            with running_rig(rig_dir, delivery=delivery) as rig:
                expect(rig.post('/rig/jobs', {'ticket': duo['ticket']}), 200)
                with self.assertRaises(RemoteDisconnected):
                    rig.post('/rig/actions', {'duo_id': duo['duo_id'],
                                              'request_id': 'ink-run', 'action': 'pull'})
                self.assertEqual(len(rig.workbench.rig._device_state()[1]), 1)
                drops.clear()
                recovered = expect(rig.post('/rig/actions', {
                    'duo_id': duo['duo_id'], 'request_id': 'ink-run', 'action': 'pull'}), 200)
                self.assertEqual(recovered['status'], 'pulled')
                self.assertEqual(len(rig.workbench.rig._device_state()[1]), 1)


if __name__ == '__main__':
    unittest.main()

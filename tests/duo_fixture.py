"""Double-paper workday demo over real HTTP, with real statuses and samples."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.http_fixture import running_rig, running_workshop
from tests.workshop_fixture import expect, issue, paper_page, register, sign

LESSON = Path(__file__).resolve().parents[1] / 'examples' / 'lesson.json'


def base_print(client, paper_id):
    expect(client.post('/print', paper_page(client, paper_id).form('/print')), 200)


def run_day(workshop, rig):
    mark = json.loads(LESSON.read_text(encoding='utf-8'))['mark']
    mount = register(workshop, mark)
    proof = sign(workshop, mount['mount_id'])
    papers = {}
    for name in ('A', 'B', 'C', 'D'):
        papers[name] = issue(workshop, proof['proof_id'], f'duo-{name}')
        base_print(workshop, papers[name])

    groups = {}
    for names, label in ((('A', 'B'), 'AB'), (('C', 'D'), 'CD')):
        groups[label] = expect(workshop.post('/duos', {
            'request_id': f'duo-{label}',
            'left_paper_id': papers[names[0]],
            'right_paper_id': papers[names[1]],
        }), 200)
        expect(rig.post('/rig/jobs', {'ticket': groups[label]['ticket']}), 200)

    pulled = {}
    for label, request_id in (('CD', 'rig-CD'), ('AB', 'rig-AB')):
        result = expect(rig.post('/rig/actions', {
            'duo_id': groups[label]['duo_id'], 'request_id': request_id, 'action': 'pull'}), 200)
        pulled[label] = result['handoff']

    reconciled = {}
    for label in ('CD', 'AB'):
        reconciled[label] = expect(workshop.post('/duos/reconcile', {
            'duo_id': groups[label]['duo_id'], 'handoff': pulled[label]}), 200)

    samples = {}
    for label, names in (('AB', ('B', 'A')), ('CD', ('D', 'C'))):
        for name in names:
            completed = expect(workshop.post('/finish', {
                'paper_id': papers[name], 'request_id': f'finish-{name}'}), 200)
            samples[name] = expect(workshop.get(f"/samples/{completed['sample_id']}"), 200)

    rig_views = {label: expect(rig.get(f"/rig/jobs/{groups[label]['duo_id']}"), 200)
                 for label in ('AB', 'CD')}
    return {
        'mark': mark,
        'proof': proof,
        'papers': papers,
        'duos': {label: {'duo_id': duo['duo_id'], 'status': duo['status']}
                 for label, duo in groups.items()},
        'reconciled': {label: {'status': value['status'], 'stroke_id': value['stroke_id']}
                       for label, value in reconciled.items()},
        'rig_views': {label: {'status': view['status'], 'stroke_id': view['job']['stroke_id'],
                              'actions': view['actions']}
                      for label, view in rig_views.items()},
        'samples': {name: {'sample_id': sample['sample_id'], 'duo_id': sample['duo_id'],
                           'stroke_id': sample['stroke_id'], 'slot': sample['slot']}
                    for name, sample in samples.items()},
        'face_receipts': {
            name: [layer for layer in sample['layers'] if layer['layer'] == '面色'][0]['receipt_id']
            for name, sample in samples.items()
        },
    }


def main():
    with TemporaryDirectory(prefix='duo-workshop-') as workshop_dir, \
            TemporaryDirectory(prefix='duo-rig-') as rig_dir:
        with running_workshop(workshop_dir) as workshop, running_rig(rig_dir) as rig:
            print(json.dumps(run_day(workshop, rig), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

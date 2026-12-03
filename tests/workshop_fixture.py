import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from tests.http_fixture import running_workshop


LESSON = Path(__file__).resolve().parents[1] / 'examples' / 'lesson.json'


def lesson():
    return json.loads(LESSON.read_text(encoding='utf-8'))


def expect(reply, status):
    if reply.status != status:
        raise AssertionError(f'HTTP {reply.status} != {status}: {reply.html}')
    return reply.data


def register(client, mark=None):
    return expect(client.post('/mounts', {'mark': mark or lesson()['mark']}), 200)


def proof_fields(mount_id, **overrides):
    fields = lesson()
    del fields['mark']
    fields.update(overrides)
    fields['mount_id'] = mount_id
    if not isinstance(fields['layers'], str):
        fields['layers'] = json.dumps(fields['layers'], ensure_ascii=False)
    return fields


def sign(client, mount_id, **overrides):
    return expect(client.post('/proofs', proof_fields(mount_id, **overrides)), 201)


def issue(client, proof_id, request_id):
    fields = {'proof_id': proof_id, 'request_id': request_id}
    return expect(client.post('/papers', fields), 201)['paper']['paper_id']


def paper_page(client, paper_id):
    reply = client.get(f'/papers/{paper_id}')
    expect(reply, 200)
    return reply.page


def print_next(client, paper_id):
    form = paper_page(client, paper_id).form('/print')
    return expect(client.post('/print', form), 200)['receipt']


def finish(client, paper_id, request_id):
    return expect(client.post('/finish', {'paper_id': paper_id, 'request_id': request_id}), 200)


def wash(client, mount_id, request_id, action='apply'):
    return client.post('/wash', {'mount_id': mount_id, 'request_id': request_id, 'action': action})


def remount(client, mount_id, mark):
    return expect(client.post('/mounts/return', {'mount_id': mount_id, 'mark': mark}), 200)


def emit(case_id, inputs, expected, actual, downstream_expected, downstream_actual, paths, oracle):
    if expected != actual or downstream_expected != downstream_actual:
        raise AssertionError(f'{case_id} does not match the independent expected result')
    scenario = {
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': paths, 'oracle': oracle,
    }
    print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False, separators=(',', ':')))


def run_sample_day(client):
    inputs = lesson()
    mount = register(client, inputs['mark'])
    proof = sign(client, mount['mount_id'])
    paper_id = issue(client, proof['proof_id'], 'demo-paper')
    original_page = paper_page(client, paper_id)
    if original_page.details['proof'] != proof:
        raise AssertionError('the issued paper lost its fixed proof')
    base_form = original_page.form('/print')
    base = expect(client.post('/print', base_form), 200)['receipt']
    second = print_next(client, paper_id)
    completed = finish(client, paper_id, 'demo-finish')
    sample = expect(client.get(f'/samples/{completed["sample_id"]}'), 200)
    permit = expect(wash(client, mount['mount_id'], 'demo-wash'), 200)
    washed = expect(wash(client, mount['mount_id'], 'demo-wash', 'perform'), 200)
    new_mount = remount(client, mount['mount_id'], inputs['mark'])
    later_proof = sign(client, new_mount['mount_id'])
    old_sample = expect(client.get(f'/papers/{paper_id}/sample'), 200)
    prior = expect(client.get('/print/' + quote(base_form['request_id'], safe='')), 200)
    if (permit['status'], washed['status']) != ('granted', 'washed') or not washed['wash_id']:
        raise AssertionError('the screen did not complete its normal turnover')
    if new_mount['mount_id'] == mount['mount_id'] or later_proof['mount_id'] != new_mount['mount_id']:
        raise AssertionError('remount did not issue a new usable identity')
    if sample != old_sample or prior['receipt'] != base or base['receipt_id'] == second['receipt_id']:
        raise AssertionError('historical ink or sample identity changed')
    expected_grids = [['底色', [[0, 1]]], ['面色', [[1, 2]]]]
    actual_grids = [[layer['name'], layer['cells']] for layer in proof['layers']]
    sample_grids = [[layer['layer'], layer['cells']] for layer in sample['layers']]
    emit('v1', inputs, expected_grids, actual_grids, expected_grids, sample_grids,
         ['proof/registration.py', 'proof/coverage.py', 'proof/issue.py', 'sample/read.py'],
         '手算向右平移一格并合并重复底色格，再核对固定成样')
    return {'proof': proof, 'paper_id': paper_id, 'sample': sample,
            'receipts': [base, second], 'wash': washed, 'new_mount': new_mount, 'new_proof': later_proof}


def main():
    with TemporaryDirectory(prefix='silkscreen-demo-') as directory:
        with running_workshop(directory) as client:
            print(json.dumps(run_sample_day(client), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

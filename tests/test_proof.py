import unittest
from tempfile import TemporaryDirectory

from tests.http_fixture import running_workshop
from tests.workshop_fixture import emit, expect, issue, paper_page, proof_fields, register, sign


class ProofTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.client = self.enterContext(running_workshop(directory))
        self.mount_id = register(self.client)['mount_id']

    def test_v1_translate_and_bind(self):
        layers = [{'name': '底色', 'cells': [[0, 0]]}, {'name': '面色', 'cells': [[1, 1]]}]
        proof = sign(self.client, self.mount_id, layers=layers)
        paper_id = issue(self.client, proof['proof_id'], 'paper-v1')
        bound = paper_page(self.client, paper_id).details['proof']
        expected = [{'name': '底色', 'cells': [[0, 1]]}, {'name': '面色', 'cells': [[1, 2]]}]
        self.assertEqual(proof['layers'], expected)
        self.assertEqual(bound, proof)
        emit('v1', {'rows': 2, 'columns': 3, 'dr': 0, 'dc': 1, 'layers': layers},
             expected, proof['layers'], expected, bound['layers'],
             ['proof/registration.py', 'proof/coverage.py', 'paper/binding.py'],
             '逐格手算列加一并按输入层序核对原纸绑定')

    def test_v1_duplicate_cells(self):
        layers = [{'name': '底色', 'cells': [[1, 1], [0, 0], [1, 1], [0, 0]]}]
        proof = sign(self.client, self.mount_id, layers=layers)
        self.assertEqual(proof['layers'], [{'name': '底色', 'cells': [[0, 1], [1, 2]]}])

    def test_v1_frozen_binding(self):
        original = sign(self.client, self.mount_id)
        paper = issue(self.client, original['proof_id'], 'original')
        new = sign(self.client, self.mount_id, layers=[{'name': '新面色', 'cells': [[0, 1]]}])
        self.assertNotEqual(original['proof_id'], new['proof_id'])
        other = issue(self.client, new['proof_id'], 'new')
        self.assertEqual(paper_page(self.client, paper).details['proof'], original)
        self.assertEqual(paper_page(self.client, other).details['proof'], new)
        self.assertEqual(self.client.post('/papers', {'proof_id': new['proof_id'], 'request_id': 'original'}).status, 409)

    def test_v1_independent_papers(self):
        proof = sign(self.client, self.mount_id)
        first = issue(self.client, proof['proof_id'], 'first')
        second = issue(self.client, proof['proof_id'], 'second')
        self.assertNotEqual(first, second)
        self.assertEqual(issue(self.client, proof['proof_id'], 'first'), first)
        first_form = paper_page(self.client, first).form('/print')
        expect(self.client.post('/print', first_form), 200)
        untouched = paper_page(self.client, second).details['progress']
        self.assertEqual(untouched['layers'], [])
        self.assertEqual(untouched['paper']['status'], 'issued')

    def test_v2_reject_whole_proof(self):
        response = self.client.post('/proofs', proof_fields(self.mount_id,
            layers=[{'name': '底色', 'cells': [[0, 2]]}]))
        self.assertEqual(expect(response, 400)['status'], 'outside_paper')
        self.assertEqual(self.client.get('/proofs/1').status, 404)
        self.assertEqual(self.client.post('/papers', {'proof_id': 1, 'request_id': 'bad'}).status, 404)

    def test_v2_partial_overflow(self):
        layers = [{'name': '底色', 'cells': [[0, 0]]}, {'name': '面色', 'cells': [[0, 1], [0, 2]]}]
        response = self.client.post('/proofs', proof_fields(self.mount_id, layers=layers))
        self.assertEqual(expect(response, 400)['status'], 'outside_paper')
        self.assertEqual(self.client.get('/proofs/1').status, 404)
        good = sign(self.client, self.mount_id)
        self.assertEqual(good['proof_id'], 1)

    def test_v2_empty_layer(self):
        for supplied in ([], [{'name': '空层', 'cells': []}], [{'name': '漏格'}]):
            with self.subTest(layers=supplied):
                response = self.client.post('/proofs', proof_fields(self.mount_id, layers=supplied))
                self.assertEqual(expect(response, 400)['status'], 'invalid_input')
        self.assertEqual(self.client.get('/proofs/1').status, 404)

    def test_registration_requires_integer_inputs(self):
        for overrides in ({'rows': 0}, {'dr': '0.5'}, {'columns': -1},
                          {'layers': [{'name': '底', 'cells': [[True, 1]]}]},
                          {'layers': [{'name': '底', 'cells': [[0, 0.0]]}]}):
            with self.subTest(overrides=overrides):
                response = self.client.post('/proofs', proof_fields(self.mount_id, **overrides))
                self.assertEqual(response.status, 400)
        self.assertEqual(self.client.get('/proofs/1').status, 404)

    def test_each_paper_edge_and_negative_offset(self):
        for dr, dc, cell in ((-1, 0, [0, 0]), (0, -1, [0, 0]), (1, 0, [1, 0]), (0, 1, [0, 2])):
            with self.subTest(dr=dr, dc=dc, cell=cell):
                response = self.client.post('/proofs', proof_fields(self.mount_id, dr=dr, dc=dc,
                    layers=[{'name': '边缘', 'cells': [cell]}]))
                self.assertEqual(expect(response, 400)['status'], 'outside_paper')
        proof = sign(self.client, self.mount_id, dr=-1, dc=-1,
                     layers=[{'name': '边内', 'cells': [[1, 1]]}])
        self.assertEqual(proof['layers'][0]['cells'], [[0, 0]])

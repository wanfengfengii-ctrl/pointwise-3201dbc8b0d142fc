import argparse
import json
import socket
from dataclasses import asdict
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlsplit
from uuid import uuid4

from paper.binding import read_bound_proof
from paper.finish import finish_paper, get_finish_result
from paper.issue import get_paper, issue_paper
from press.duos import get_duo, issue_duo, reconcile_duo
from press.duopage import duo_collection_page, duo_page, rig_job_page, rig_page
from press.forms import action_form, html_page, print_page, render_print_result, result_page
from press.rig import RigReplyLost
from press.rigwork import open_rig_site
from press.submissions import PrintResult, check_print_replay, get_print_request, print_layer
from press.workbench import open_workbench
from proof.issue import get_proof, make_proof
from proof.registration import PaperSize, Registration
from sample.read import read_sample, sample_for_paper, sample_payload
from screen.mount import get_current_mount, get_mount, register_initial_mount
from screen.reports import record_paper_report
from screen.return_mount import mount_screen
from screen.wash import read_wash_result, wash_screen
from workshop_errors import Conflict, NotFound, WorkshopError, require_text


MOUNT_LABELS = {'mounted': '可用', 'granted': '获准清洗', 'washed': '已洗待重装'}
WASH_LABELS = {'pending': '待核', 'rejected': '拒绝清洗', 'granted': '正式清洗许可', 'washed': '实际清洗原执'}
WASH_REASONS = {
    'active_paper': '仍有已起印的原纸在办',
    'unverified_report': '现场回报尚未查实',
    'wrong_mount': '该任次已经不是当前装版',
    'not_available': '当前任次已有清洗安排',
    'clear': '无在办原纸，现场回报已查实',
}


def _integer(value):
    try:
        return int(value, 10)
    except ValueError:
        raise WorkshopError('纸幅、偏移和编号须用整数') from None


def _number(value):
    result = _integer(value)
    if not 0 < result < 2**63:
        raise WorkshopError('编号超出范围')
    return result


def _link(path, label):
    return f'<p><a href="{escape(path)}">{escape(label)}</a></p>'


def _workshop_home(mount):
    if mount is None:
        return html_page('丝网课工作台', '''<section><h2>初次装版</h2>
<form method="post" action="/mounts"><label>套准标记 <input name="mark" required></label>
<button>登记装版</button></form></section>''')
    mid = mount.mount_id
    body = f'<p>当前装版 {mid} · {escape(mount.mark)} · {MOUNT_LABELS[mount.status]}</p>'
    body += '''<section><h2>按号查阅</h2><form method="get" action="/lookup">
<label>原纸号 <input name="paper_id" type="number" min="1" required></label>
<button>打开原纸</button></form>
<form method="get" action="/lookup"><label>清洗请求号 <input name="wash_id" required></label>
<button>查询清洗</button></form>
<form method="get" action="/lookup"><label>双纸单号 <input name="duo_id" type="number" min="1" required></label>
<button>查询双纸单</button></form></section>'''
    body += _link('/duos', '双纸领单与查阅')
    if mount.status == 'mounted':
        body += f'''<section><h2>签发校样</h2><form method="post" action="/proofs">
<input type="hidden" name="mount_id" value="{mid}">
<label>行数 <input type="number" name="rows" value="2" min="1" required></label>
<label>列数 <input type="number" name="columns" value="3" min="1" required></label>
<label>行偏移 <input type="number" name="dr" value="0" required></label>
<label>列偏移 <input type="number" name="dc" value="1" required></label>
<label>有序图层 <textarea name="layers" rows="4" required>[{{"name":"底色","cells":[[0,0]]}},{{"name":"面色","cells":[[1,1]]}}]</textarea></label>
<button>签发校样</button></form></section>
<section><h2>领取原纸</h2><form method="post" action="/papers">
<label>校样号 <input name="proof_id" type="number" min="1" required></label>
<label>领纸请求号 <input name="request_id" value="{uuid4().hex}" required></label>
<button>领纸</button></form></section>'''
        body += '<section><h2>版务</h2>' + action_form('/wash', '申请清洗', {
            'mount_id': mid, 'request_id': uuid4().hex, 'action': 'apply',
        }) + '</section>'
    if mount.status == 'washed':
        body += f'''<section><h2>重装</h2><form method="post" action="/mounts/return">
<input type="hidden" name="mount_id" value="{mid}">
<label>套准标记 <input name="mark" value="{escape(mount.mark)}" required></label>
<button>重装网版</button></form></section>'''
    return html_page('丝网课工作台', body)


class WorkshopHandler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    @property
    def workbench(self):
        return self.server.workbench

    def log_message(self, format, *args):
        pass

    def _respond(self, status, content):
        payload = content.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _post_rig(self):
        path = urlsplit(self.path).path.rstrip('/')
        routes = {
            '/rig/jobs': (self._rig_load, ('ticket',)),
            '/rig/actions': (self._rig_action, ('duo_id', 'request_id', 'action')),
        }
        entry = routes.get(path)
        if entry is None:
            self.close_connection = True
            raise NotFound('没有该台架办理入口')
        operation, fields = entry
        values = self._form()
        if values.keys() != set(fields):
            raise WorkshopError('表单字段缺失或多余')
        return operation(**values)

    def _rig_get(self, parts, query):
        if not parts:
            fields = self._fields(query) if query else {}
            if fields.keys() == {'duo_id'}:
                return self._rig_job_page(_number(fields['duo_id']))
            if fields:
                raise WorkshopError('请输入要查阅的双纸单号')
            return 200, rig_page(self.workbench.rig.list_jobs())
        if len(parts) == 2 and parts[0] == 'jobs':
            return self._rig_job_page(_number(parts[1]))
        raise NotFound('没有该台架网页')

    def _rig_load(self, ticket):
        job = self.workbench.rig.load(ticket)
        payload = {'status': job.status, 'duo_id': job.duo_id,
                   'job': {'duo_id': job.duo_id, 'proof_id': job.proof_id,
                           'mount_id': job.mount_id, 'left_paper_id': job.left_paper_id,
                           'right_paper_id': job.right_paper_id, 'status': job.status}}
        return 200, result_page('领入台架', payload, _link(f'/rig/jobs/{job.duo_id}', '查看工单'))

    def _rig_job_page(self, duo_id):
        job = self.workbench.rig.get_job(duo_id)
        status = {'ready': 200, 'pending': 202, 'pulled': 200, 'removed': 200}[job.status]
        return status, rig_job_page(job)

    def _rig_action(self, duo_id, request_id, action):
        require_text(request_id, '台架请求号')
        self._checkpoint('before_rig_action', request_id)
        job = self.workbench.rig.act(_number(duo_id), request_id, action)
        self._checkpoint('after_rig_action', request_id)
        payload = {'status': job.status, 'outcome': job.status,
                   'duo_id': job.duo_id, 'stroke_id': job.stroke_id,
                   'handoff': job.handoff}
        status = 202 if job.status == 'pending' else 200
        return status, result_page('台架已办理', payload, _link(f'/rig/jobs/{job.duo_id}', '查看工单'))

    def _dispatch(self, route):
        try:
            status, content = route()
        except WorkshopError as error:
            status = error.status
            content = result_page(str(error), {'status': error.code, 'message': str(error)})
        except _DropReply:
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        except RigReplyLost:
            # The device committed or refused; the caller re-sends the same
            # request id and the ledger reconciles the actual device state.
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        try:
            self._respond(status, content)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _checkpoint(self, phase, request_id):
        delivery = self.server.delivery
        if delivery is not None and not delivery(phase, request_id):
            raise _DropReply

    @staticmethod
    def _fields(encoded):
        try:
            fields = parse_qs(encoded, keep_blank_values=True, strict_parsing=True,
                              encoding='utf-8', errors='strict', max_num_fields=16)
        except ValueError:
            raise WorkshopError('无法读取表单字段') from None
        if any(len(values) != 1 for values in fields.values()):
            raise WorkshopError('表单字段重复')
        return {key: values[0] for key, values in fields.items()}

    def _form(self):
        if self.headers.get_content_type() != 'application/x-www-form-urlencoded':
            self.close_connection = True
            raise WorkshopError('请提交网页表单')
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 1_000_000:
                raise ValueError
            body = self.rfile.read(length).decode('utf-8')
        except ValueError:
            self.close_connection = True
            raise WorkshopError('表单长度或编码不合法') from None
        return self._fields(body)

    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)

    def _get(self):
        url = urlsplit(self.path)
        parts = tuple(unquote(part) for part in url.path.split('/') if part)
        if hasattr(self.workbench, 'rig'):
            if not parts:
                return 200, rig_page(self.workbench.rig.list_jobs())
            if parts[0] == 'rig':
                return self._rig_get(parts[1:], url.query)
            raise NotFound('台架站点不办理工作台网页')
        if not parts:
            with self.workbench.screen() as db:
                return 200, _workshop_home(get_current_mount(db))
        if parts == ('lookup',):
            fields = self._fields(url.query)
            if fields.keys() == {'paper_id'}:
                return self._paper_page(_number(fields['paper_id']))
            if fields.keys() == {'wash_id'}:
                return self._wash_page(fields['wash_id'])
            if fields.keys() == {'duo_id'}:
                return self._duo_page(_number(fields['duo_id']))
            raise WorkshopError('请输入要查阅的原号')
        if parts == ('duos',):
            with self.workbench.press() as db:
                ids = [row[0] for row in db.execute('SELECT duo_id FROM duos ORDER BY duo_id DESC')]
                duos = [get_duo(db, duo_id) for duo_id in ids]
            return 200, duo_collection_page(duos)
        if len(parts) == 3 and parts[0] == 'papers' and parts[2] == 'sample':
            with self.workbench.press() as db:
                sample = read_sample(db, sample_for_paper(db, _number(parts[1])))
                payload = sample_payload(db, sample)
            return 200, result_page('固定样件', payload)
        if len(parts) != 2:
            raise NotFound('没有该网页')
        collection, reference = parts
        if collection == 'papers':
            return self._paper_page(_number(reference))
        if collection == 'duos':
            return self._duo_page(_number(reference))
        if collection == 'proofs':
            with self.workbench.press() as db:
                return 200, self._proof_page(get_proof(db, _number(reference)))
        if collection == 'samples':
            with self.workbench.press() as db:
                sample = read_sample(db, _number(reference))
                return 200, result_page('固定样件', sample_payload(db, sample))
        if collection == 'mounts':
            with self.workbench.screen() as db:
                mount = get_mount(db, _number(reference))
            if mount is None:
                raise NotFound('没有该装版任次')
            return 200, result_page('装版任次', mount)
        if collection == 'print':
            return self._print_lookup(reference)
        if collection == 'finish':
            with self.workbench.press() as db:
                return self._finish_page(get_finish_result(db, reference))
        if collection == 'wash':
            return self._wash_page(reference)
        raise NotFound('没有该网页')

    def _post(self):
        if hasattr(self.workbench, 'rig'):
            if not urlsplit(self.path).path.startswith('/rig'):
                raise NotFound('台架站点不办理工作台网页')
            return self._post_rig()
        routes = {
            '/mounts': (self._register, ('mark',)),
            '/mounts/return': (self._remount, ('mount_id', 'mark')),
            '/proofs': (self._make_proof, ('mount_id', 'rows', 'columns', 'dr', 'dc', 'layers')),
            '/papers': (self._issue, ('proof_id', 'request_id')),
            '/print': (self._print, ('paper_id', 'layer', 'request_id')),
            '/finish': (self._finish, ('paper_id', 'request_id')),
            '/wash': (self._wash, ('mount_id', 'request_id', 'action')),
            '/duos': (self._issue_duo, ('request_id', 'left_paper_id', 'right_paper_id')),
            '/duos/reconcile': (self._reconcile_duo, ('duo_id', 'handoff')),
        }
        entry = routes.get(urlsplit(self.path).path)
        if entry is None:
            self.close_connection = True
            raise NotFound('没有该办理入口')
        operation, fields = entry
        values = self._form()
        if values.keys() != set(fields):
            raise WorkshopError('表单字段缺失或多余')
        return operation(**values)

    def _register(self, mark):
        with self.workbench.screen(write=True) as db:
            mount = register_initial_mount(db, mark)
        return 200, result_page('初次装版', mount)

    def _remount(self, mount_id, mark):
        with self.workbench.screen(write=True) as db:
            mount = mount_screen(db, _number(mount_id), mark)
        return 200, result_page('新装版', mount)

    @staticmethod
    def _proof_page(proof):
        form = action_form('/papers', '依此校样领纸', {'proof_id': proof.proof_id, 'request_id': uuid4().hex})
        return result_page('固定校样', proof, form)

    def _make_proof(self, mount_id, rows, columns, dr, dc, layers):
        try:
            layers = json.loads(layers)
        except (ValueError, RecursionError):
            raise WorkshopError('图层须填写有效的 JSON') from None
        size = PaperSize(_integer(rows), _integer(columns))
        registration = Registration(_integer(dr), _integer(dc))
        with self.workbench.screen(write=True) as screen_db:
            mount = get_mount(screen_db, _number(mount_id))
            with self.workbench.press(write=True) as press_db:
                proof = make_proof(press_db, mount, size, registration, layers)
        return 201, self._proof_page(proof)

    def _issue(self, proof_id, request_id):
        with self.workbench.screen(write=True) as screen_db:
            mount = get_current_mount(screen_db)
            with self.workbench.press(write=True) as press_db:
                paper = issue_paper(press_db, _number(proof_id), request_id, mount)
                proof = read_bound_proof(press_db, paper)
        return 201, result_page('原纸已领', {'paper': asdict(paper), 'proof': asdict(proof)},
                                _link(f'/papers/{paper.paper_id}', '打开原纸'))

    def _paper_page(self, paper_id):
        with self.workbench.press() as db:
            paper = get_paper(db, paper_id)
        with self.workbench.screen() as db:
            mount = get_mount(db, paper.binding.mount_id)
        with self.workbench.press(write=True) as db:
            paper = get_paper(db, paper_id)
            sample_id = sample_for_paper(db, paper_id) if paper.status == 'finished' else None
            return 200, print_page(db, paper_id, mount, sample_id)

    def _print_lookup(self, request_id):
        with self.workbench.press() as db:
            try:
                request = get_print_request(db, request_id)
            except Conflict as error:
                return 409, result_page(str(error), {'status': error.code,
                                                     'message': str(error),
                                                     'request_id': request_id})
            result = check_print_replay(db, request.paper_id, request.layer, request_id)
        if result is None:
            result = PrintResult(request_id, request.paper_id, request.layer, 'pending', None)
        return self._print_response(result)

    @staticmethod
    def _print_response(result):
        status = {'printed': 200, 'pending': 202, 'expired': 409}[result.status]
        return status, render_print_result(result)

    def _print(self, paper_id, layer, request_id):
        paper_id = _number(paper_id)
        self._checkpoint('before_print', request_id)
        with self.workbench.press() as db:
            replay = check_print_replay(db, paper_id, layer, request_id)
            paper = get_paper(db, paper_id)
            proof = read_bound_proof(db, paper)
        first = layer == proof.layers[0].name
        if replay is None:
            mount = None
            if first:
                # Publish the unresolved arrival in the same screen transaction
                # that observes availability. Release it before the press commits.
                with self.workbench.screen(write=True) as db:
                    mount = get_mount(db, proof.mount_id)
                    if mount is not None and mount.status == 'mounted':
                        record_paper_report(db, proof.mount_id, paper_id, 'pending', request_id)
            self._checkpoint('before_impression', request_id)
            with self.workbench.press(write=True) as db:
                result = print_layer(db, paper_id, layer, request_id, mount)
            self._checkpoint('after_print', request_id)
        else:
            result = replay
        if first and result.receipt is not None:
            with self.workbench.screen(write=True) as db:
                record_paper_report(db, proof.mount_id, paper_id, 'started', str(result.receipt.receipt_id))
        return self._print_response(result)

    @staticmethod
    def _finish_page(result):
        actions = _link(f'/papers/{result.paper_id}', '返回原纸')
        if result.sample_id is not None:
            actions += _link(f'/samples/{result.sample_id}', '领取固定样件')
            return 200, result_page('已完印', result, actions)
        actions += action_form('/finish', '按原号复核完印', {'paper_id': result.paper_id,
                                                           'request_id': result.request_id})
        return 409, result_page('图层未齐，可续印', result, actions)

    def _finish(self, paper_id, request_id):
        with self.workbench.press(write=True) as db:
            result = finish_paper(db, _number(paper_id), request_id)
            paper = get_paper(db, result.paper_id)
        if result.sample_id is not None:
            self._checkpoint('after_finish', request_id)
            with self.workbench.screen(write=True) as db:
                record_paper_report(db, paper.binding.mount_id, paper.paper_id, 'finished', str(result.sample_id))
        return self._finish_page(result)

    @staticmethod
    def _wash_response(result):
        actions = ''
        if result.reason in WASH_REASONS:
            actions = f'<p>{WASH_REASONS[result.reason]}</p>'
        if result.status in {'pending', 'granted'}:
            action = 'apply' if result.status == 'pending' else 'perform'
            label = '按原号核回' if action == 'apply' else '凭许可实洗'
            actions += action_form('/wash', label, {'mount_id': result.mount_id,
                                                    'request_id': result.request_id, 'action': action})
        actions += _link(f'/wash/{quote(result.request_id, safe="")}', '查看原清洗申请')
        status = {'pending': 202, 'rejected': 409, 'granted': 200, 'washed': 200}[result.status]
        return status, result_page(WASH_LABELS[result.status], result, actions)

    def _wash_page(self, request_id):
        with self.workbench.screen() as db:
            return self._wash_response(read_wash_result(db, request_id))

    def _wash(self, mount_id, request_id, action):
        require_text(request_id, '清洗请求号')
        self._checkpoint('before_wash', request_id)
        with self.workbench.screen(write=True) as db:
            result = wash_screen(db, _number(mount_id), request_id, action)
        self._checkpoint('after_wash', request_id)
        return self._wash_response(result)

    def _duo_page(self, duo_id):
        with self.workbench.press(write=True) as db:
            duo = get_duo(db, duo_id)
            return 200, duo_page(db, duo)

    def _issue_duo(self, request_id, left_paper_id, right_paper_id):
        require_text(request_id, '双纸请求号')
        self._checkpoint('before_duo', request_id)
        with self.workbench.press(write=True) as db:
            duo = issue_duo(db, request_id, _number(left_paper_id), _number(right_paper_id))
        self._checkpoint('after_duo', request_id)
        payload = {'status': duo.status,
                   'duo': {'duo_id': duo.duo_id, 'proof_id': duo.proof_id, 'mount_id': duo.mount_id,
                           'left_paper_id': duo.left_paper_id,
                           'right_paper_id': duo.right_paper_id, 'status': duo.status},
                   'duo_id': duo.duo_id,
                   'left_paper_id': duo.left_paper_id, 'right_paper_id': duo.right_paper_id,
                   'ticket': duo.ticket()}
        actions = _link(f'/duos/{duo.duo_id}', '打开双纸单')
        return 200, result_page('双纸单已领', payload, actions)

    def _reconcile_duo(self, duo_id, handoff):
        self._checkpoint('before_reconcile', handoff)
        with self.workbench.press(write=True) as db:
            duo = reconcile_duo(db, _number(duo_id), handoff)
        self._checkpoint('after_reconcile', handoff)
        payload = {'status': duo.status, 'outcome': duo.status,
                   'duo': {'duo_id': duo.duo_id, 'proof_id': duo.proof_id, 'mount_id': duo.mount_id,
                           'left_paper_id': duo.left_paper_id,
                           'right_paper_id': duo.right_paper_id, 'status': duo.status},
                   'duo_id': duo.duo_id, 'stroke_id': duo.stroke_id}
        actions = _link(f'/duos/{duo.duo_id}', '查看双纸单')
        if duo.status == 'pulled':
            for paper_id in (duo.left_paper_id, duo.right_paper_id):
                actions += _link(f'/papers/{paper_id}', f'返回原纸 {paper_id} 完印')
        return 200, result_page('双纸单已核回', payload, actions)


class _DropReply(Exception):
    pass


class WorkshopServer(ThreadingHTTPServer):
    def __init__(self, workbench, port, delivery):
        self.workbench = workbench
        self.delivery = delivery
        super().__init__(('127.0.0.1', port), WorkshopHandler)


def serve_workshop(workbench, port=8000, delivery=None):
    return WorkshopServer(workbench, port, delivery)


def main(argv=None):
    parser = argparse.ArgumentParser(description='丝网课校样工作台')
    parser.add_argument('--directory', default='workshop-day')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--rig', action='store_true', help='以台架站点启动')
    args = parser.parse_args(argv)
    workbench = open_rig_site(args.directory) if args.rig else open_workbench(args.directory)
    with serve_workshop(workbench, args.port) as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()

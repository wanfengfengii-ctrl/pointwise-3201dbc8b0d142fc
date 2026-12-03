"""HTML rendering for the double-paper entry, both workshop and rig."""

from dataclasses import asdict
from html import escape
from uuid import uuid4

from paper.binding import read_bound_proof
from paper.progress import get_progress
from press.forms import action_form, details, html_page
from sample.read import sample_for_paper
from workshop_errors import NotFound

DUO_LABELS = {'pending': '待核', 'pulled': '已实刮', 'removed': '已撤下'}
RIG_LABELS = {'ready': '台架领妥，可办', 'pending': '现场实刮待核',
              'pulled': '已实刮', 'removed': '已撤下'}


def _paper_lines(db, duo, paper_id):
    progress = get_progress(db, paper_id)
    proof = read_bound_proof(db, progress.paper)
    base = progress.layers[0] if progress.layers else None
    base_text = (f'底色原执 {base.receipt_id}（{escape(base.layer)}）'
                 if base is not None else '尚无底色原执')
    return (f'<li>原纸 {paper_id} · 槽位 {duo.slot_for(paper_id)} · 校样 {proof.proof_id}'
            f' · {base_text}</li>')


def _sample_text(db, paper_id):
    try:
        return sample_for_paper(db, paper_id)
    except NotFound:
        return None


def duo_page(db, duo):
    body = (f'<p>双纸单 {duo.duo_id} · {DUO_LABELS[duo.status]} · 校样 {duo.proof_id} · '
            f'装版 {duo.mount_id}</p>'
            f'<ol>{_paper_lines(db, duo, duo.left_paper_id)}'
            f'{_paper_lines(db, duo, duo.right_paper_id)}</ol>')
    if duo.status == 'pending':
        body += f'''<section><h2>核回原组现场结果</h2><form method="post" action="/duos/reconcile">
<input type="hidden" name="duo_id" value="{duo.duo_id}">
<label>台架结果件 <textarea name="handoff" rows="3" required></textarea></label>
<button>核回</button></form></section>'''
    if duo.status == 'pulled':
        body += (f'<p>同组实刮号 {duo.stroke_id}。两纸面色已同时记账。</p>')
        for paper_id in (duo.left_paper_id, duo.right_paper_id):
            body += f'<p><a href="/papers/{paper_id}">返回原纸 {paper_id} 完印</a></p>'
    body += (f'<section><h2>工作台发给台架的领件</h2>'
             f'<pre id="ticket">{escape(duo.ticket())}</pre>'
             f'<p>单字段文本，可复制后带到台架。</p></section>')
    payload = {'duo': asdict(duo),
               'reason': 'awaiting_handoff' if duo.status == 'pending' else None,
               'slots': {'left': duo.left_paper_id, 'right': duo.right_paper_id},
               'samples': {str(duo.left_paper_id): _sample_text(db, duo.left_paper_id),
                           str(duo.right_paper_id): _sample_text(db, duo.right_paper_id)}}
    return html_page(f'双纸单 {duo.duo_id}', body + details(payload))


def duo_collection_page(duos, message=None):
    body = ''
    if message:
        body += f'<p>{escape(message)}</p>'
    body += f'''<section><h2>领取双纸单</h2><form method="post" action="/duos">
<label>双纸请求号 <input name="request_id" value="{uuid4().hex}" required></label>
<label>左纸号 <input name="left_paper_id" type="number" min="1" required></label>
<label>右纸号 <input name="right_paper_id" type="number" min="1" required></label>
<button>领取双纸单</button></form></section>'''
    body += '''<section><h2>按号查阅</h2><form method="get" action="/lookup">
<label>双纸单号 <input name="duo_id" type="number" min="1" required></label>
<button>查询双纸单</button></form>
<form method="get" action="/lookup"><label>纸号 <input name="paper_id" type="number" min="1" required></label>
<button>打开原纸</button></form></section>'''
    if duos:
        rows = ''.join(
            f'<li><a href="/duos/{duo.duo_id}">双纸单 {duo.duo_id}</a> · 左 {duo.left_paper_id} '
            f'· 右 {duo.right_paper_id} · {DUO_LABELS[duo.status]}</li>' for duo in duos)
        body += f'<section><h2>本站双纸单</h2><ol>{rows}</ol></section>'
    return html_page('双纸领单与查阅', body)


def rig_page(jobs, message=None):
    body = ''
    if message:
        body += f'<p>{escape(message)}</p>'
    body += '''<section><h2>领入工作台领件</h2><form method="post" action="/rig/jobs">
<label>领件 <textarea name="ticket" rows="3" required></textarea></label>
<button>领入台架</button></form></section>
<section><h2>按单查询</h2><form method="get" action="/rig">
<label>双纸单号 <input name="duo_id" type="number" min="1" required></label>
<button>查询工单</button></form></section>'''
    if jobs:
        rows = ''.join(
            f'<li><a href="/rig/jobs/{job.duo_id}">双纸单 {job.duo_id}</a> · '
            f'{RIG_LABELS[job.status]} · 左 {job.left_paper_id} · 右 {job.right_paper_id}</li>'
            for job in jobs)
        body += f'<section><h2>台架工单</h2><ol>{rows}</ol></section>'
    return html_page('台架领件', body)


def rig_job_page(job):
    body = (f'<p>双纸单 {job.duo_id} · {RIG_LABELS[job.status]} · 校样 {job.proof_id} · '
            f'装版 {job.mount_id}</p>'
            f'<ol><li>左纸 {job.left_paper_id}（left）</li>'
            f'<li>右纸 {job.right_paper_id}（right）</li></ol>')
    if job.status == 'pending':
        body += (f'<p>上一步实刮结果待核，请按原请求号 {escape(job.request_id or "")} '
                 f'重投同一动作；未落墨时也可撤下。</p>')
    if job.status == 'ready':
        body += action_form('/rig/actions', '夹紧实刮（pull）',
                            {'duo_id': job.duo_id, 'request_id': uuid4().hex, 'action': 'pull'})
        body += action_form('/rig/actions', '撤下未刮（remove）',
                            {'duo_id': job.duo_id, 'request_id': uuid4().hex, 'action': 'remove'})
    if job.terminal:
        body += (f'<p>结局 {RIG_LABELS[job.status]}'
                 + (f' · 实刮号 {job.stroke_id}' if job.stroke_id else '') + '</p>')
        body += (f'<section><h2>台架结果件</h2>'
                 f'<pre id="handoff">{escape(job.handoff or "")}</pre></section>')
    actions = ['pull', 'remove'] if job.status == 'ready' else []
    payload = {'job': asdict(job), 'status': job.status, 'actions': actions,
               'reason': 'awaiting_previous_reply' if job.status == 'pending' else None}
    return html_page(f'台架工单 {job.duo_id}', body + details(payload))

import json
from dataclasses import asdict, is_dataclass
from html import escape
from uuid import uuid4

from paper.binding import read_bound_proof
from paper.progress import get_progress
from press.duos import held_duo_for_paper
from press.start import first_print_status
from press.submissions import open_print_request
from screen.mount import ScreenMount


PRINT_LABELS = {
    'printed': '实印原执', 'pending': '待核', 'expired': '已失效', 'ready': '可起印',
    'printing': '可续印', 'finishable': '可完印', 'finished': '已完印',
}


def html_page(title, body):
    return f'''<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · 丝网课</title>
<style>
:root {{font: 16px/1.55 system-ui,sans-serif; color:#23322c; background:#f4f1e7}}
body {{max-width:60rem; margin:auto; padding:1.25rem}}
a {{color:#165b49}} h1,h2 {{line-height:1.2}}
section,pre {{padding:1rem; border:1px solid #d7d6c6; border-radius:.5rem; background:#fffef8}}
section {{margin-block:1rem}} pre {{overflow:auto}} form {{margin:.75rem 0}}
button,input,textarea {{font:inherit}} button {{background:#165b49; color:white; padding:.35rem .75rem; border:0; border-radius:.3rem}}
label {{display:block; margin:.4rem 0}} textarea {{width:min(100%,36rem)}}
</style>
<body><header><nav><a href="/">工作台</a></nav></header><main>
<h1>{escape(title)}</h1>{body}</main></body></html>'''


def details(value):
    if is_dataclass(value):
        value = asdict(value)
    return '<pre id="details">' + escape(json.dumps(value, ensure_ascii=False, indent=2)) + '</pre>'


def result_page(title, value, actions=''):
    return html_page(title, actions + details(value))


def action_form(action, label, fields):
    inputs = ''.join(
        f'<input type="hidden" name="{escape(key)}" value="{escape(str(value))}">'
        for key, value in fields.items()
    )
    return f'<form method="post" action="{escape(action)}">{inputs}<button>{escape(label)}</button></form>'


def _print_fields(request):
    return {'paper_id': request.paper_id, 'layer': request.layer, 'request_id': request.request_id}


def print_page(db, paper_id, mount: ScreenMount | None, sample_id=None):
    progress = get_progress(db, paper_id)
    proof = read_bound_proof(db, progress.paper)
    if progress.paper.status == 'issued':
        state = first_print_status(progress.paper, mount)
    elif progress.paper.status == 'finished':
        state = 'finished'
    elif progress.next_layer is None:
        state = 'finishable'
    else:
        state = 'printing'

    printed = {item.layer: item.receipt_id for item in progress.layers}
    layers = []
    for layer in proof.layers:
        coordinates = '、'.join(f'({row}, {column})' for row, column in layer.cells)
        receipt_id = printed.get(layer.name)
        outcome = '待印' if receipt_id is None else f'已印，原执 {receipt_id}'
        layers.append(f'<li>{escape(layer.name)} · {coordinates} · {outcome}</li>')
    body = (
        f'<p>校样 {proof.proof_id} · 装版 {proof.mount_id} · {escape(proof.mark)}</p>'
        f'<h2>{PRINT_LABELS[state]}</h2><ol>{"".join(layers)}</ol>'
    )
    held = held_duo_for_paper(db, paper_id)
    if held is not None:
        body += (f'<p>该纸在双纸单 {held.duo_id} 待核，'
                 f'槽位 {held.slot_for(paper_id)}，不能以旧单印面色、另组或完印。</p>')
        body += f'<p><a href="/duos/{held.duo_id}">查看双纸单 {held.duo_id}</a></p>'
    elif state in {'ready', 'printing'}:
        request = open_print_request(db, paper_id, progress.next_layer)
        body += action_form('/print', f'实印 {request.layer}', _print_fields(request))
    if held is None and progress.paper.status != 'finished':
        body += action_form('/finish', '完印核对', {'paper_id': paper_id, 'request_id': uuid4().hex})
    if sample_id is not None:
        body += f'<p><a href="/samples/{sample_id}">领取固定样件 {sample_id}</a></p>'
    payload = {'status': state, 'progress': asdict(progress), 'proof': asdict(proof),
               'sample_id': sample_id,
               'held_duo': None if held is None else {'duo_id': held.duo_id, 'slot': held.slot_for(paper_id)}}
    return html_page(f'原纸 {paper_id}', body + details(payload))


def render_print_result(result):
    body = f'<p><a href="/papers/{result.paper_id}">返回原纸 {result.paper_id}</a></p>'
    if result.status == 'pending':
        body += action_form('/print', '按原号核回', _print_fields(result))
    return result_page(PRINT_LABELS[result.status], result, body)

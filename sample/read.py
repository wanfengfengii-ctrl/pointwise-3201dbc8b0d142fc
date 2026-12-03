import sqlite3
from dataclasses import asdict

from sample.seal import get_sealed_sample
from workshop_errors import NotFound


def sample_for_paper(db: sqlite3.Connection, paper_id):
    row = db.execute('SELECT sample_id FROM samples WHERE paper_id = ?', (paper_id,)).fetchone()
    if row is None:
        raise NotFound('此原纸尚无固定样件')
    return row['sample_id']


def read_sample(db: sqlite3.Connection, sample_id):
    return get_sealed_sample(db, sample_id)


def sample_payload(db: sqlite3.Connection, sample):
    """The sealed sample plus its duo group, stroke and slot when it has one."""
    from press.duos import pulled_duo_for_paper
    payload = asdict(sample)
    duo = pulled_duo_for_paper(db, sample.paper_id)
    if duo is None:
        payload.update({'duo_id': None, 'stroke_id': None, 'slot': None})
    else:
        payload.update({'duo_id': duo.duo_id, 'stroke_id': duo.stroke_id,
                        'slot': duo.slot_for(sample.paper_id)})
    return payload

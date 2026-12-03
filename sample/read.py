import sqlite3

from sample.seal import get_sealed_sample
from workshop_errors import NotFound


def sample_for_paper(db: sqlite3.Connection, paper_id):
    row = db.execute('SELECT sample_id FROM samples WHERE paper_id = ?', (paper_id,)).fetchone()
    if row is None:
        raise NotFound('此原纸尚无固定样件')
    return row['sample_id']


def read_sample(db: sqlite3.Connection, sample_id):
    return get_sealed_sample(db, sample_id)

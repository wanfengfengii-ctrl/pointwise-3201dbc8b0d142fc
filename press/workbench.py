import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from paper.finish import initialize_finishes
from paper.issue import initialize_papers
from paper.progress import initialize_progress
from press.receipts import initialize_receipts
from press.submissions import initialize_print_requests
from press.duos import initialize_duos
from proof.issue import initialize_proofs
from sample.seal import initialize_samples
from screen.mount import initialize_mounts
from screen.reports import initialize_reports
from screen.wash import initialize_washes


@dataclass(frozen=True)
class Workbench:
    directory: Path

    @contextmanager
    def _transaction(self, filename, write):
        with closing(sqlite3.connect(self.directory / filename, isolation_level=None, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
            if not write:
                db.execute('PRAGMA query_only = ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            with db:
                yield db

    def press(self, write=False):
        return self._transaction('press.sqlite3', write)

    def screen(self, write=False):
        return self._transaction('screen.sqlite3', write)


def initialize_workbench(workbench):
    workbench.directory.mkdir(parents=True, exist_ok=True)
    with workbench.press(write=True) as db:
        initialize_proofs(db)
        initialize_papers(db)
        initialize_print_requests(db)
        initialize_duos(db)
        initialize_receipts(db)
        initialize_progress(db)
        initialize_samples(db)
        initialize_finishes(db)
    with workbench.screen(write=True) as db:
        initialize_mounts(db)
        initialize_reports(db)
        initialize_washes(db)
    return workbench


def open_workbench(directory):
    return initialize_workbench(Workbench(Path(directory).resolve()))

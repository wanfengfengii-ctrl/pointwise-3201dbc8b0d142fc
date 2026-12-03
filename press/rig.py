import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from workshop_errors import Conflict, WorkshopError, require_text


class RigReplyLost(Exception):
    pass


@dataclass(frozen=True)
class Clamp:
    epoch: int
    closed: bool


@dataclass(frozen=True)
class Stroke:
    number: int
    mark: str | None


class RawRig:
    def __init__(self, database, delivery=None):
        self._database = str(database)
        self._delivery = delivery
        with self._transaction(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS clamp (id INTEGER PRIMARY KEY CHECK (id = 1), "
                       "epoch INTEGER NOT NULL, closed INTEGER NOT NULL CHECK (closed IN (0, 1)))")
            db.execute("INSERT OR IGNORE INTO clamp VALUES (1, 0, 0)")
            db.execute("CREATE TABLE IF NOT EXISTS strokes (number INTEGER PRIMARY KEY, mark TEXT)")

    @contextmanager
    def _transaction(self, write=False):
        with closing(sqlite3.connect(self._database, uri=True, isolation_level=None, timeout=10)) as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            with db:
                yield db

    @staticmethod
    def _clamp(db):
        epoch, closed = db.execute("SELECT epoch, closed FROM clamp WHERE id = 1").fetchone()
        return Clamp(epoch, bool(closed))

    def _checkpoint(self, phase, attempt):
        if self._delivery is not None and not self._delivery(phase, attempt):
            raise RigReplyLost(phase)

    def read(self):
        with self._transaction() as db:
            return self._clamp(db), tuple(Stroke(*row) for row in db.execute(
                "SELECT number, mark FROM strokes ORDER BY number"))

    def set_clamp(self, epoch, closed, *, attempt=None):
        if type(epoch) is not int or type(closed) is not bool:
            raise WorkshopError("夹具任次或开闭值格式不符")
        self._checkpoint("before_clamp", attempt)
        with self._transaction(write=True) as db:
            current = self._clamp(db)
            if current.epoch != epoch or current.closed == closed:
                raise Conflict("夹具所见已变或已经处于该位置")
            db.execute("UPDATE clamp SET epoch = epoch + 1, closed = ? WHERE id = 1", (closed,))
            changed = self._clamp(db)
        self._checkpoint("after_clamp", attempt)
        return changed

    def stroke(self, epoch, mark=None, *, attempt=None):
        if type(epoch) is not int:
            raise WorkshopError("夹具任次须为整数")
        if mark is not None:
            require_text(mark, "实刮印记")
        self._checkpoint("before_stroke", attempt)
        with self._transaction(write=True) as db:
            current = self._clamp(db)
            if not current.closed or current.epoch != epoch:
                raise Conflict("这次夹具已不在实刮位置")
            cursor = db.execute("INSERT INTO strokes (mark) VALUES (?)", (mark,))
            result = Stroke(cursor.lastrowid, mark)
        self._checkpoint("after_stroke", attempt)
        return result


def _unmarked_day(database, pull_first):
    rig = RawRig(database)
    first = rig.set_clamp(0, True)
    if pull_first:
        rig.stroke(first.epoch)
    end = rig.set_clamp(first.epoch, False)
    second = rig.set_clamp(end.epoch, True)
    try:
        rig.stroke(first.epoch)
    except Conflict:
        pass
    else:
        raise AssertionError("旧夹具竟可实刮")
    if not pull_first:
        rig.stroke(second.epoch)
    rig.set_clamp(second.epoch, False)
    return RawRig(database).read()


def probe(left, right):
    a = _unmarked_day(left, True)
    b = _unmarked_day(right, False)
    assert a == b == (Clamp(4, False), (Stroke(1, None),))
    marked = RawRig(left, lambda phase, attempt: (phase, attempt) != ("after_stroke", "drop"))
    current = marked.set_clamp(4, True)
    try:
        marked.stroke(current.epoch, "夹边记号", attempt="drop")
    except RigReplyLost:
        pass
    else:
        raise AssertionError("未模拟失答")
    live, strokes = RawRig(left).read()
    assert live == current and strokes == (Stroke(1, None), Stroke(2, "夹边记号"))
    print(f"无印记两轨迹读回相同 {a}")
    print(f"失答后实刮仍可读回 {strokes[-1]}")


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        root = Path(directory)
        probe(root / "first.sqlite3", root / "second.sqlite3")

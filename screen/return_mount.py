import sqlite3

from screen.mount import create_mount, mount_after
from screen.wash import washed_current_mount
from workshop_errors import Conflict, require_text


def mount_screen(db: sqlite3.Connection, mount_id, mark):
    require_text(mark, '套准标记')
    prior = mount_after(db, mount_id)
    if prior is not None:
        if prior.mark != mark:
            raise Conflict('该次清洗已按另一标记交还')
        return prior
    washed_current_mount(db, mount_id)
    return create_mount(db, mark, remounted_from=mount_id)

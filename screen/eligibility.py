from enum import Enum

from screen.mount import get_current_mount
from screen.reports import read_mount_report


class WashEligibility(str, Enum):
    CLEAR = 'clear'
    ACTIVE = 'active_paper'
    UNVERIFIED = 'unverified_report'
    WRONG_MOUNT = 'wrong_mount'
    UNAVAILABLE = 'not_available'


def assess_wash_eligibility(db, mount_id):
    current = get_current_mount(db)
    if current is None or current.mount_id != mount_id:
        return WashEligibility.WRONG_MOUNT
    if current.status != 'mounted':
        return WashEligibility.UNAVAILABLE
    observations = read_mount_report(db, mount_id)
    if observations.active_papers:
        return WashEligibility.ACTIVE
    if observations.unverified_papers:
        return WashEligibility.UNVERIFIED
    return WashEligibility.CLEAR

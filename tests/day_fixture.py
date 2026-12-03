"""Full demo: the original proof day, then the double-paper day."""

import json
from tempfile import TemporaryDirectory

from tests.duo_fixture import run_day as run_duo_day
from tests.http_fixture import running_rig, running_workshop
from tests.workshop_fixture import run_sample_day


def main():
    with TemporaryDirectory(prefix='demo-classic-') as classic_dir:
        with running_workshop(classic_dir) as workshop:
            classic = run_sample_day(workshop)
    with TemporaryDirectory(prefix='demo-duo-') as workshop_dir, \
            TemporaryDirectory(prefix='demo-rig-') as rig_dir:
        with running_workshop(workshop_dir) as workshop, running_rig(rig_dir) as rig:
            duo = run_duo_day(workshop, rig)
    print(json.dumps({'classic': classic, 'duo': duo}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

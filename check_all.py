import subprocess
import sys


def run(argv):
    print('+', ' '.join(argv), flush=True)
    return subprocess.run(argv).returncode


def main():
    checks = [
        [sys.executable, '-B', 'check_project.py'],
        [sys.executable, '-B', '-m', 'press.rig'],
    ]
    for argv in checks:
        if run(argv) != 0:
            return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

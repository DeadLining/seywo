#!/usr/bin/env python3
"""Run Seywo tests in the exact hash-pinned environment used by CI."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SEYWO = ROOT / 'seywo'
CWD = SEYWO


def environment(source=None):
    env = {key: value for key, value in (source or os.environ).items()
           if key not in {'PYTHONPATH', 'PYTHONHOME'}}
    env.update(PYTHONNOUSERSITE='1', PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    return env


def command(args=()):
    return [
        'uv', 'run', '--no-config', '--no-project', '--isolated',
        '--python', '3.12',
        '--with-requirements', str(SEYWO / 'runtime/requirements.lock'),
        '--with', 'pytest',
        'python', '-I', '-X', 'utf8', '-m', 'pytest', '-q', '-c', str(SEYWO / 'pyproject.toml'),
        *(args or [str(SEYWO / 'tests')]),
    ]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if shutil.which('uv') is None:
        print('Seywo tests require uv: https://docs.astral.sh/uv/getting-started/installation/', file=sys.stderr)
        return 2
    return subprocess.run(command(argv), cwd=CWD, env=environment(), check=False).returncode


if __name__ == '__main__':
    raise SystemExit(main())

import importlib.util
import tomllib
from pathlib import Path

import pytest

from test_portable_stdio import _require_locked_mcp

ROOT = Path(__file__).resolve().parents[1]


def _test_runner():
    path = ROOT.parent / 'scripts/test-seywo.py'
    spec = importlib.util.spec_from_file_location('seywo_test_runner', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_pytest_warning_filter_does_not_require_an_optional_package_class():
    config = tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))
    filters = config['tool']['pytest']['ini_options']['filterwarnings']
    assert filters == ["error:Field 'lifespan' has an incomplete definition:Warning"]


def test_locked_mcp_check_fails_instead_of_skipping(monkeypatch):
    import importlib.metadata
    real = importlib.metadata.version
    monkeypatch.setattr(importlib.metadata, 'version', lambda name: '0.0.0' if name == 'mcp' else real(name))
    with pytest.raises(RuntimeError, match=r'requires mcp==1\.30\.0; test environment has mcp==0\.0\.0'):
        _require_locked_mcp()


def test_standard_runner_uses_the_locked_isolated_environment():
    runner = _test_runner()
    command = runner.command()
    assert command[0] == 'uv'
    assert '--isolated' in command
    assert '--with-requirements' in command
    lock = Path(command[command.index('--with-requirements') + 1])
    assert lock == ROOT / 'runtime/requirements.lock'
    assert runner.CWD == ROOT
    assert command[command.index('python') + 1:] == ['-I', '-X', 'utf8', '-m', 'pytest', '-q', '-c',
        str(ROOT / 'pyproject.toml'), str(ROOT / 'tests')]
    selected = runner.command(['tests/test_watcher.py', '-k', 'retry'])
    assert selected[-3:] == ['tests/test_watcher.py', '-k', 'retry']
    assert str(ROOT / 'tests') not in selected
    env = runner.environment({'PYTHONPATH': 'unsafe', 'PYTHONHOME': 'unsafe', 'KEEP': 'yes'})
    assert env == {'KEEP': 'yes', 'PYTHONNOUSERSITE': '1', 'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}

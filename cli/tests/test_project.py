import os
import time
from pathlib import Path

import httpx
import pytest
from rich.console import Console

from cli.project import apply_file, location, project
from server.project import mock_turn
from shared.project import ProjectTurn


@pytest.mark.skipif(os.getenv('PRIVATEAI_TEST_DOCKER') != '1', reason='Requires pinned local Docker image')
def test_cancel_active_container():
    import subprocess
    from cli.project import test_snapshot
    from shared.project import Source
    source = Source(name='test_slow.py',content='import time, unittest\nclass Slow(unittest.TestCase):\n    def test_wait(self): time.sleep(25)\n')
    before = set(subprocess.check_output(['docker','ps','-aq','--filter','name=privateai-test-'],text=True).splitlines())
    start = time.monotonic()
    with pytest.raises(InterruptedError): test_snapshot([source],cancelled=lambda:time.monotonic()-start>2)
    assert time.monotonic()-start < 20
    after = set(subprocess.check_output(['docker','ps','-aq','--filter','name=privateai-test-'],text=True).splitlines())
    assert not (after-before)


@pytest.mark.skipif(os.name != 'nt', reason='Windows shell')
@pytest.mark.parametrize('shell', ['powershell', 'cmd'])
def test_fixed_shell_inventory(shell):
    from cli.project import inspect_workspace
    from shared.project import Source
    assert 'пример.py' in inspect_workspace([Source(name='lib/пример.py', content='')], shell)


@pytest.mark.parametrize('name', ['../outside.py', '/outside.py', '.git/hooks/hook.py', 'test.ps1', '.env', 'x:y.py'])
def test_project_rejects_path(tmp_path, name):
    with pytest.raises(ValueError):
        location(tmp_path, name)


def test_create_conflict_backup(tmp_path):
    assert apply_file(tmp_path, 'hello.py', None, 'first\n') is None
    with pytest.raises(ValueError):
        apply_file(tmp_path, 'hello.py', None, 'wrong')
    backup = apply_file(tmp_path, 'hello.py', b'first\n', 'second\n')
    assert backup.read_bytes() == b'first\n' and (tmp_path / 'hello.py').read_bytes() == b'second\n'
    os.link(tmp_path / 'hello.py', tmp_path / 'alias.py')
    with pytest.raises(ValueError):
        location(tmp_path, 'alias.py')


@pytest.mark.skipif(os.getenv('PRIVATEAI_TEST_DOCKER') != '1', reason='Requires pinned local Docker image')
def test_repair_with_real_unittest(tmp_path):
    broken = 'def add(a, b)\n    return a + b\n'
    (tmp_path / 'calc.py').write_bytes(broken.encode())
    (tmp_path / 'test_calc.py').write_text('import unittest\nfrom calc import add\nclass Calc(unittest.TestCase):\n'
                                          '    def test_sum(self): self.assertEqual(add(1, 2), 3)\n')
    turns = []
    def backend(req):
        turn = ProjectTurn.model_validate_json(req.content)
        turns.append(turn)
        return httpx.Response(200, json=mock_turn(turn).model_dump())
    with httpx.Client(base_url='http://test', transport=httpx.MockTransport(backend)) as client:
        project(client, tmp_path, ['calc.py', 'test_calc.py'], 'Исправить синтаксис', console=Console(),
                approve=lambda _: True)
    assert turns[-1].results[0].startswith('tests failed') and turns[-1].results[-1].startswith('tests passed')
    assert (tmp_path / 'calc.py').read_text().startswith('def add(a, b):')
    assert next(tmp_path.glob('*.privateai-bak')).read_bytes() == broken.encode()

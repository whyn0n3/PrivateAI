from pathlib import Path

import httpx
import pytest
from rich.console import Console

from cli.checkpoint import checkpoint
from cli.project import project


def test_resume_refuses_overlap_and_drift(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'profile'))
    target = tmp_path / 'doc.md'; target.write_text('first')
    calls = []
    def reply(req):
        calls.append(req)
        if len(calls) == 1: return httpx.Response(200,json={'tool':'write_file','file':1,'content':'edited'})
        if len(calls) == 2: raise httpx.ReadError('offline')
        return httpx.Response(200,json={'tool':'finish','report':'done'})
    with httpx.Client(base_url='http://local',transport=httpx.MockTransport(reply)) as client:
        def run(saved, save, approve):
            project(client,tmp_path,['doc.md'],'Edit',approve=approve,console=Console(),saved=saved,save=save)
        with checkpoint() as (task_id, saved, save):
            with pytest.raises(httpx.ReadError): run(saved,save,lambda _: True)
            with pytest.raises(ValueError,match='открыта'), checkpoint(task_id): pass
        with checkpoint(task_id) as (_, saved, save):
            assert saved['results'] == ['staged: doc.md']
            target.write_text('external')
            with pytest.raises(ValueError,match='изменились'): run(saved,save,lambda _: True)
            target.write_text('edited'); run(saved,save,lambda _: False)
            assert len(calls) == 2
            run(saved,save,lambda _: True)
        with checkpoint(task_id) as (_, saved, save):
            assert saved['done']


def test_trust_does_not_authorize_write(tmp_path):
    with httpx.Client(base_url='http://local',transport=httpx.MockTransport(lambda req: httpx.Response(200,json={
        'tool':'write_file','file':1,'content':'changed'}))) as client:
        approvals = iter([True, True, False])
        project(client,tmp_path,['new.md'],'Create',approve=lambda _: next(approvals),console=Console(),trusted=['run_tests'])
    assert not (tmp_path/'new.md').exists()


def test_read_only_survives_resume(tmp_path):
    state = {}
    def broken(request): raise httpx.ReadError('offline')
    with httpx.Client(base_url='http://local',transport=httpx.MockTransport(broken)) as client:
        with pytest.raises(httpx.ReadError):
            project(client,tmp_path,['x.py'],'edit',approve=lambda _: True,console=Console(),read_only=True,save=state.update)
    def proposal(request): return httpx.Response(200,json={'tool':'write_file','file':1,'content':'text'})
    with httpx.Client(base_url='http://local',transport=httpx.MockTransport(proposal)) as client:
        with pytest.raises(ValueError,match='не разрешена'):
            project(client,tmp_path,['x.py'],'edit',approve=lambda _: True,console=Console(),saved=state)
    assert not (tmp_path/'x.py').exists()

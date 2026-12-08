import asyncio
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
from pathlib import Path
import runpy
import sys
import types
from unittest.mock import AsyncMock
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'source'))
from asl_allmon.logs import LogService, LogError
from asl_allmon import allmon3_server
HOOK = runpy.run_path(str(ROOT/'source/helpers/connection-log'))
READER = runpy.run_path(str(ROOT/'source/helpers/log-reader'))

@pytest.fixture
def service(tmp_path):
    manifest = tmp_path/'manifest.json'; manifest.write_text('{"nodes":["59521","529991","999"]}')
    return LogService(['59521','529991'], manifest, tmp_path/'nodes.json')

def test_scopes_and_independent_persistent_switches(service):
    assert service.nodes == ['529991','59521']  # never permit non-local manifest node
    service.set_enabled('59521', False)
    state = service.snapshot(['59521'])
    assert state == {'nodes': [{'node':'59521','enabled':False}], 'messages_allowed':False, 'refresh_seconds':5}
    assert service.snapshot(['59521','529991'])['messages_allowed']
    again = LogService(service.nodes, service.settings.parent/'manifest.json', service.settings)
    assert again.snapshot(['59521'])['nodes'][0]['enabled'] is False
    assert HOOK['enabled']('59521', service.settings) is False
    assert HOOK['enabled']('529991', service.settings) is True
    assert service.settings.stat().st_mode & 0o777 == 0o644

def test_concurrent_updates_and_invalid_values(service):
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda node:service.set_enabled(node, False), service.nodes))
    assert service._settings() == {'59521':False,'529991':False}
    before = service.settings.read_bytes()
    for node, value in [('999',True),('59521','false'),('59521',0),('../x',True)]:
        with pytest.raises(LogError): service.set_enabled(node,value)
    assert service.settings.read_bytes() == before
    service.settings.write_text('broken')
    with pytest.raises(LogError): service.set_enabled('59521',True)
    assert service.settings.read_text() == 'broken'
    assert HOOK['enabled']('59521', service.settings)  # never lose logs on corrupt gate

def test_hook_respects_each_node_without_deleting_history(service,tmp_path):
    log = tmp_path/'connectlog'
    emit = HOOK['emit']
    assert emit(log,'CONNECT','59521','111',service.settings)
    original = log.read_text()
    service.set_enabled('59521',False)
    assert not emit(log,'DISCONNECT','59521','111',service.settings)
    assert log.read_text() == original
    assert emit(log,'CONNECT','529991','222',service.settings)
    service.set_enabled('59521',True)
    assert emit(log,'DISCONNECT','59521','111',service.settings)
    lines=log.read_text().splitlines()
    assert len(lines)==3 and 'local=529991 remote=222' in lines[1]
    with pytest.raises(ValueError): emit(log,'CONNECT','59521','injected\nrecord',service.settings)
    assert len(log.read_text().splitlines())==3

def test_reader_scope_bounds_missing_rotation_and_symlinks(tmp_path):
    read = READER['read_log']; p=tmp_path/'log'
    assert not read(p,'connections','59521',200)['exists']
    p.write_text('stamp event=CONNECT local=529991 remote=59521\nstamp event=CONNECT local=595210 remote=4\nstamp event=CONNECT local=59521 remote=529990\n')
    result=read(p,'connections','59521',200)
    assert len(result['lines'])==1 and 'remote=529990' in result['lines'][0]
    p.rename(tmp_path/'log.1');p.write_text('new file <script>not executed</script>\n')
    assert read(p,'messages','-',200)['lines']==['new file <script>not executed</script>']
    link=tmp_path/'link';link.symlink_to(p)
    with pytest.raises(OSError):read(link,'messages','-',200)
    p.write_text(('x'*200+'\n')*2000)
    result=read(p,'messages','-',1000)
    assert result['truncated'] and len(result['lines'])==1000
    assert sum(map(len,result['lines']))<READER['MAX_BYTES']

@pytest.mark.asyncio
async def test_http_permissions_mutation_validation_and_origin(service,monkeypatch):
    server=allmon3_server.ServerWS.__new__(allmon3_server.ServerWS)
    server.logs=service
    service.read=AsyncMock(return_value={'lines':['safe'],'exists':True,'truncated':False})
    server.server_security=types.SimpleNamespace(
        session_db={n:types.SimpleNamespace(user=n) for n in ['one','both','admin','other']},
        restricted_users={'one','both','other'},
        restrictdb={'one59521','both59521','both529991','other999'})
    async def session(request):return {'auth_sess':request.headers.get('X-Test-User')}
    monkeypatch.setattr(allmon3_server,'get_session',session)
    app=web.Application()
    app.add_routes([web.get('/logs/state',server._ServerWS__logs_state),
        web.get('/logs/{kind:connections|messages}',server._ServerWS__logs_read),
        web.post('/logs/nodes/{node:[0-9]+}',server._ServerWS__logs_toggle)])
    async with TestClient(TestServer(app)) as client:
        for path in ['/logs/state','/logs/messages','/logs/connections?node=59521']:
            assert (await client.get(path)).status==403
        assert (await client.post('/logs/nodes/59521',json={'enabled':False})).status==403
        one={'X-Test-User':'one'};both={'X-Test-User':'both'}
        r=await client.get('/logs/state',headers=one);assert (await r.json())['SUCCESS']['nodes']==[{'node':'59521','enabled':True}]
        assert r.headers['Cache-Control']=='no-store'
        for path in ['/logs/messages','/logs/connections?node=529991','/logs/connections?node=999']:
            assert (await client.get(path,headers=one)).status==403
        service.read.assert_not_called()
        assert (await client.get('/logs/connections?node=59521',headers=one)).status==200
        assert (await client.get('/logs/messages',headers=both)).status==200
        assert (await client.post('/logs/nodes/529991',headers=one,json={'enabled':False})).status==403
        assert not service.settings.exists()
        assert (await client.post('/logs/nodes/59521',headers={**one,'Origin':'https://evil.example'},json={'enabled':False})).status==403
        assert (await client.post('/logs/nodes/59521',headers=one,data={'enabled':'false'})).status==415
        for payload in [[],{'enabled':'false'},{'enabled':True,'node':'529991'},{'enabled':1}]:
            assert (await client.post('/logs/nodes/59521',headers=one,json=payload)).status==400
        assert not service.settings.exists()
        assert (await client.post('/logs/nodes/59521',headers=one,json={'enabled':False})).status==200
        assert service._settings()=={'59521':False}
        assert (await client.get('/logs/state',headers={'X-Test-User':'other'})).status==403
        assert (await client.post('/logs/nodes/59521',headers=one,json={'enabled':True})).status==200

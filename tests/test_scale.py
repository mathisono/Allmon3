"""Scale invariants using temporary stores and fake helpers; never AMI/RF."""
import asyncio
import contextlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import AsyncMock

import pytest
from asl_allmon.audio import AudioService, AudioError
from asl_allmon.logs import LogService, LogError

@pytest.fixture
def audio(tmp_path):
    service = AudioService(tmp_path/'state', tmp_path/'cache', list(range(10000, 11000)), None)
    service.initialize()
    return service

def seed_jobs(service, nodes, count, status='pending'):
    with service._db() as db:
        db.executemany('INSERT INTO jobs(id,name,node,items,status,created_at) VALUES(?,?,?,?,?,?)',
            [(f'{node}-{i}', 'test', node, '[]', status, i) for node in nodes for i in range(count)])

def test_thousand_idle_nodes_use_two_connections(audio):
    original = audio._db
    calls = []
    @contextlib.contextmanager
    def counted():
        calls.append(1)
        with original() as db:
            yield db
    audio._db = counted
    audio._due_schedules()
    assert audio._claim_jobs() == []
    assert len(calls) == 2

def test_page_scope_stable_ties_and_active_controls(audio):
    seed_jobs(audio, [10000,10001], 251, 'done')
    with audio._db() as db:
        db.execute("UPDATE jobs SET status='playing' WHERE id='10000-0'")
    seen = []
    for offset in [0,100,200]:
        state = audio.snapshot([10000,10001], selected_node=10000, offsets={'jobs':offset})
        assert len(state['jobs']) <= 100
        assert {j['node'] for j in state['jobs']} == {10000}
        assert state['paging']['jobs'] == {'offset':offset,'limit':100,'total':251}
        assert [j['id'] for j in state['active_jobs']] == ['10000-0']
        seen.extend(j['id'] for j in state['jobs'])
    assert len(set(seen)) == len(seen) == 251
    with pytest.raises(AudioError):
        audio.snapshot([10000], selected_node=10001)
    with pytest.raises(AudioError):
        audio.snapshot([10000], offsets={'jobs':-1})

def test_concurrent_claimers_respect_global_cap_and_one_per_node(audio):
    seed_jobs(audio, audio.nodes, 10)
    with ThreadPoolExecutor(2) as pool:
        batches = list(pool.map(lambda _: audio._claim_jobs(), range(2)))
    jobs = sum(batches, [])
    assert len(jobs) == len({j['node'] for j in jobs}) == 8
    assert all(j['id'].endswith('-0') for j in jobs)
    assert audio._claim_jobs() == []
    # A paused/control-failed row still owns its node and its capacity slot.
    with audio._db() as db:
        db.execute("UPDATE jobs SET status='paused' WHERE id=?", (jobs[0]['id'],))
        db.execute("UPDATE jobs SET status='done' WHERE id=?", (jobs[1]['id'],))
    claimed = audio._claim_jobs()
    assert len(claimed) == 1
    assert claimed[0]['node'] != jobs[0]['node']

def test_due_schedule_batches_are_bounded_and_never_replayed(audio):
    now = time.time()
    with audio._db() as db:
        db.executemany('INSERT INTO schedules(id,name,node,items,recurrence,next_at) VALUES(?,?,?,?,?,?)',
            [(str(i),'test',10000+i,'[]','once',now-600) for i in range(1000)])
    audio._due_schedules()
    with audio._db() as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 500
    audio._due_schedules()
    audio._due_schedules()
    with audio._db() as db:
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE status='missed'").fetchone()[0] == 1000
    assert audio._claim_jobs() == []

@pytest.fixture
def logs(tmp_path):
    manifest=tmp_path/'manifest.json'
    manifest.write_text(json.dumps({'nodes':[str(n) for n in range(10000,11000)]}))
    return LogService(range(10000,11000),manifest,tmp_path/'settings.json')

@pytest.mark.asyncio
async def test_log_reads_coalesce_and_survive_client_cancellation(logs):
    started=asyncio.Event(); release=asyncio.Event()
    async def helper(*args):
        started.set(); await release.wait(); return {'lines':['test']}
    logs._read_once=AsyncMock(side_effect=helper)
    clients=[asyncio.create_task(logs.read('connections','10000',100)) for _ in range(100)]
    await started.wait()
    clients[0].cancel()
    await asyncio.gather(clients[0],return_exceptions=True)
    release.set()
    assert all(r=={'lines':['test']} for r in await asyncio.gather(*clients[1:]))
    assert await logs.read('connections','10000',100) == {'lines':['test']}
    logs._read_once.assert_awaited_once()
    await logs.close()

@pytest.mark.asyncio
async def test_log_read_backlog_and_shutdown_are_bounded(logs):
    gate=asyncio.Event()
    logs._read_once=AsyncMock(side_effect=lambda *args: None)
    async def helper(*args): await gate.wait()
    logs._read_once.side_effect=helper
    clients=[asyncio.create_task(logs.read('connections',str(n),100)) for n in range(10000,10016)]
    # Each client registers its coalesced task before awaiting it.
    await asyncio.sleep(0)
    assert len(logs.read_tasks)==16
    with pytest.raises(LogError,match='busy'):
        await logs.read('connections','10016',100)
    await logs.close()
    results=await asyncio.gather(*clients,return_exceptions=True)
    assert all(isinstance(r,asyncio.CancelledError) for r in results)
    assert not logs.read_tasks and not logs.read_cache

@pytest.mark.asyncio
async def test_log_cache_is_bounded(logs):
    logs._read_once=AsyncMock(return_value={'lines':[]})
    for n in range(10000,10050): await logs.read('connections',str(n),100)
    assert len(logs.read_cache)==32
    await logs.close()

@pytest.mark.asyncio
async def test_log_helpers_cap_processes_and_reap_on_shutdown(logs, monkeypatch):
    processes=[]
    class Process:
        returncode=None
        def __init__(self): self.killed=False; self.reaped=False; self.gate=asyncio.Event()
        async def communicate(self):
            await self.gate.wait(); self.reaped=True; return b'{"lines":[]}', b''
        def kill(self): self.killed=True; self.returncode=-9; self.gate.set()
    async def spawn(*args, **kwargs):
        proc=Process(); processes.append(proc); return proc
    monkeypatch.setattr(asyncio, 'create_subprocess_exec', spawn)
    clients=[asyncio.create_task(logs.read('connections',str(n),100)) for n in range(10000,10004)]
    for _ in range(4): await asyncio.sleep(0)
    assert len(processes)==2
    await logs.close()
    await asyncio.gather(*clients,return_exceptions=True)
    assert all(p.killed and p.reaped for p in processes)
    with pytest.raises(LogError,match='shutting down'):
        await logs.read('connections','10000',100)

@pytest.mark.parametrize('setting,value', [('max_active_jobs',0),('max_active_jobs',65),('max_active_jobs','oops'),('conversion_workers',0),('conversion_workers',9)])
def test_invalid_worker_limits_are_rejected(tmp_path, setting, value):
    from asl_allmon.announcement_config import AnnouncementConfig
    config=tmp_path/'announcements.ini'
    config.write_text(f'[announcements]\n{setting}={value}\n')
    with pytest.raises(ValueError): AnnouncementConfig(config)

@pytest.mark.asyncio
async def test_remote_only_monitor_does_not_poll_or_collect(tmp_path):
    service=AudioService(tmp_path/'state',tmp_path/'cache',[],None)
    from unittest.mock import Mock
    service._due_schedules=Mock(side_effect=AssertionError('no local nodes'))
    service._collect_friday=AsyncMock(side_effect=AssertionError('no local nodes'))
    task=asyncio.create_task(service.run())
    await asyncio.sleep(0)
    assert not task.done()
    task.cancel()
    await asyncio.gather(task,return_exceptions=True)
    service._due_schedules.assert_not_called()
    service._collect_friday.assert_not_called()

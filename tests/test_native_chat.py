"""Build with cargo build --locked -p agenmini-chat for real subprocess tests."""
import asyncio
import os
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from app import config, db, llm, native_chat, team_chat


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DATA_DIR', tmp_path)
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'db.sqlite')
    monkeypatch.setattr(db, '_conn', None)
    monkeypatch.setattr(llm, 'gate', llm.Gate())
    monkeypatch.setenv('AGENMINI_TEAM_CHAT_ENGINE', 'loopback')
    team_chat.init()
    db.save_bot({'id': 'writer', 'name': 'W', 'persona': 'Be brief.', 'backend': 'online', 'model': 'mini', 'tools': []})
    yield
    db.conn().close()


@pytest.fixture
def binary(monkeypatch):
    if 'AGEN_CHAT_BIN' not in os.environ:
        target = Path(os.environ.get('CARGO_TARGET_DIR', 'target'))
        name = 'agenmini-chat' + ('.exe' if os.name == 'nt' else '')
        path = next((target / profile / name for profile in ('debug', 'release') if (target / profile / name).is_file()), None)
        if not path:
            pytest.skip('Run cargo build --locked -p agenmini-chat or set AGEN_CHAT_BIN.')
        monkeypatch.setenv('AGEN_CHAT_BIN', str(path.resolve()))


def enqueue(prompt):
    return db.run('INSERT INTO team_turns(target,name,text,created) VALUES(?,?,?,?)', ('writer', 'W', prompt, 0))


def test_address_does_not_retarget_cloud_or_rewrite_paths():
    assert native_chat.address('http://[::1]:8899/v1/') == '[::1]:8899'
    assert native_chat.address('http://localhost:8080/v1') == '127.0.0.1:8080'
    for url in ('http://example.com/v1', 'http://10.0.0.1:8080/v1', 'https://localhost/v1',
                'http://localhost:99999/v1', 'http://localhost:0/v1', 'http://password@localhost/v1',
                'http://localhost/v1?api_key=test', 'http://localhost/other/v1', 'http://localhost/v1#'):
        assert native_chat.address(url) is None


@pytest.mark.asyncio
async def test_package_dispatch_missing_binary_and_source_default(room, monkeypatch):
    calls = []

    async def legacy(messages, **kwargs):
        calls.append(messages[-1]['content'])
        return {'content': 'legacy'}

    monkeypatch.setattr(llm, 'chat', legacy)
    monkeypatch.setenv('AGEN_CHAT_BIN', '/definitely/absent/agenmini-chat')
    db.set_setting('online_base', 'https://provider.example.org/v1')
    enqueue('cloud')
    await team_chat.step()
    db.set_setting('online_base', 'http://127.0.0.1:1/v1')
    turn = enqueue('local')
    await team_chat.step()
    assert 'agenmini-chat tidak tersedia' in db.one('SELECT reply FROM team_turns WHERE id=?', (turn,))['reply']
    monkeypatch.delenv('AGENMINI_TEAM_CHAT_ENGINE')
    enqueue('source')
    await team_chat.step()
    assert calls == ['cloud', 'source']


@pytest.mark.asyncio
async def test_team_worker_uses_real_native_process_and_gate(room, binary, monkeypatch):
    monkeypatch.setattr(llm, 'chat', lambda *a, **kw: pytest.fail('unexpected legacy inference'))
    db.set_setting('max_tokens', '64')
    db.set_setting('num_ctx', '320')
    db.set_setting('online_key', 'local-test-key')
    db.add_message(db.chat_for('writer', 'web', 'owner')['id'], 'user', 'private')
    db.run("INSERT INTO team_turns(target,name,text,created,status,reply,finished) VALUES('writer','W',?,0,'done','old',1)", ('z'*300,))
    calls = []

    async def endpoint(request):
        body = await request.json()
        calls.append(body)
        assert body['model'] == llm.gate.current == 'mini'
        assert llm.gate.busy and (config.DATA_DIR / 'model-busy').read_text() == 'mini'
        assert body['max_tokens'] == 64 and body['stream'] is False and 'tools' not in body
        assert request.headers['Authorization'] == 'Bearer local-test-key'
        assert 'api_key' not in body
        msg = {'role': 'assistant', 'content': '<think>private reasoning</think> first answer'}
        if len(calls) == 2:
            msg.update(tool_calls=[{'function': {'name': 'do_not_run'}}])
        return web.json_response({'choices': [{'message': msg, 'finish_reason': 'stop'}],
                                  'usage': {'prompt_tokens': 27, 'completion_tokens': 9}, 'model': 'mini-served'})

    endpoint_app = web.Application()
    endpoint_app.router.add_post('/v1/chat/completions', endpoint)
    async with TestServer(endpoint_app) as server:
        db.set_setting('online_base', str(server.make_url('/v1')))
        await llm.gate.acquire(llm.PRIO_USER)
        first = enqueue('first')
        task = asyncio.create_task(team_chat.step())
        await asyncio.sleep(0)
        assert not calls and llm.gate.waiting() == 1
        llm.gate.release()
        await task
        assert db.one('SELECT reply FROM team_turns WHERE id=?', (first,))['reply'] == 'first answer'
        assert [m['role'] for m in calls[0]['messages']] == ['system', 'user']
        db.set_setting('harness_mode', 'none')
        second = enqueue('follow up')
        await team_chat.step()
        assert db.one('SELECT status FROM team_turns WHERE id=?', (second,))['status'] == 'failed'
        assert calls[1]['messages'] == [{'role': 'user', 'content': 'Anda: first'},
            {'role': 'assistant', 'content': 'W: first answer'}, {'role': 'user', 'content': 'follow up'}]
    rows = db.q('SELECT bot,backend,model,input_tokens,output_tokens,reported FROM model_usage ORDER BY id')
    assert rows == [dict(bot='writer', backend='online', model='mini-served', input_tokens=27, output_tokens=9, reported=1)] * 2
    assert len(calls) == 2 and not llm.gate.busy and not (config.DATA_DIR / 'model-busy').exists()


@pytest.mark.asyncio
@pytest.mark.parametrize('kind', ['reasoning', 'blank', 'length', 'room-limit', 'tool', 'zero-budget', 'zero-tokens', 'over-budget', 'stream', 'redirect', 'oversized', 'http-error'])
async def test_rejects_partial_or_nontext_responses(room, binary, kind):
    calls = []

    async def endpoint(request):
        calls.append(request.path)
        if kind == 'stream':
            return web.Response(content_type='text/event-stream', text='data: [DONE]\n\n')
        if kind == 'redirect':
            return web.Response(status=307, headers={'Location': '/other'})
        if kind == 'oversized':
            return web.Response(body=b'X' * (256 * 1024 + 1))
        if kind == 'http-error':
            return web.Response(status=400, text='private provider details')
        msg = {'role': 'assistant', 'content': {'blank': '  ', 'reasoning': None, 'tool': '{"tool":"read_file","arguments":{}}'}.get(kind, 'partial')}
        if kind == 'room-limit':
            msg['content'] = 'a' * 6001
        if kind == 'reasoning':
            msg['reasoning_content'] = 'private provider details'
        return web.json_response({'choices': [{'message': msg, 'finish_reason': 'length' if kind == 'length' else 'stop'}],
                                  'usage': {'completion_tokens': {'over-budget': 4096, 'zero-tokens': 0}.get(kind, 2)}})

    endpoint_app = web.Application()
    endpoint_app.router.add_route('*', '/{any:.*}', endpoint)
    async with TestServer(endpoint_app) as server:
        db.set_setting('online_base', str(server.make_url('/v1')))
        if kind == 'zero-budget':
            db.set_setting('max_tokens', '0')
        tid = enqueue('hello')
        await team_chat.step()
        row = db.one('SELECT status,reply FROM team_turns WHERE id=?', (tid,))
        assert row['status'] == 'failed' and 'private' not in row['reply']
        assert calls == ([] if kind == 'zero-budget' else ['/v1/chat/completions'])
        assert not llm.gate.busy
        if kind == 'zero-budget':
            from app import usage_meter
            assert usage_meter.summary()['calls'] == 0


@pytest.mark.asyncio
async def test_cancel_native_turn_releases_gate_without_replay(room, binary):
    arrived, release = asyncio.Event(), asyncio.Event()

    async def endpoint(request):
        await request.read()
        arrived.set()
        await release.wait()
        return web.Response(status=503)

    endpoint_app = web.Application()
    endpoint_app.router.add_post('/v1/chat/completions', endpoint)
    async with TestServer(endpoint_app) as server:
        db.set_setting('online_base', str(server.make_url('/v1')))
        turn = enqueue('hello')
        task = asyncio.create_task(team_chat.step())
        try:
            await asyncio.wait_for(arrived.wait(), timeout=5)
        finally:
            task.cancel()
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
    assert not llm.gate.busy and not (config.DATA_DIR / 'model-busy').exists()
    team_chat.interrupt()
    assert db.one('SELECT status FROM team_turns WHERE id=?', (turn,))['status'] == 'failed'
    assert not await team_chat.step()


@pytest.mark.asyncio
async def test_unknown_usage_is_not_estimated_or_billed(room, binary):
    async def endpoint(request):
        await request.read()
        return web.json_response({'choices': [{'message': {'role': 'assistant', 'content': 'hello'}, 'finish_reason': 'stop'}]})

    endpoint_app = web.Application()
    endpoint_app.router.add_post('/v1/chat/completions', endpoint)
    async with TestServer(endpoint_app) as server:
        db.set_setting('online_base', str(server.make_url('/v1')))
        db.set_setting('model_tariffs', '{"online|mini":{"input":1,"output":2}}')
        turn = enqueue('hi')
        await team_chat.step()
        assert db.one('SELECT reply FROM team_turns WHERE id=?', (turn,))['reply'] == 'hello'
    assert db.one('SELECT model,reported,usd FROM model_usage') == {'model': 'mini', 'reported': 0, 'usd': None}


@pytest.mark.asyncio
async def test_managed_loopback_obeys_slot_capacity_and_loaded_model(room, binary, monkeypatch):
    db.run("UPDATE bots SET backend='local',model='stale' WHERE id='writer'")
    db.set_setting('max_tokens', '32')
    db.set_setting('local_model_id', 'loaded')
    db.set_setting('harness_mode', 'minimal')
    probes, requests = [], []

    async def handler(request):
        if request.path == '/health':
            probes.append(request.path)
            return web.Response()
        if request.path == '/v1/models':
            return web.json_response({'data': [{'id': 'loaded'}]})
        if request.path == '/props':
            return web.json_response({'default_generation_settings': {'n_ctx': 256}})
        requests.append(await request.json())
        return web.json_response({'choices': [{'message': {'role': 'assistant', 'content': 'ok'}, 'finish_reason': 'stop'}]})

    endpoint_app = web.Application()
    endpoint_app.router.add_route('*', '/{any:.*}', handler)
    monkeypatch.setattr(native_chat.runtime_status, '_context_cache', {})
    async with TestServer(endpoint_app) as server:
        monkeypatch.setenv('LOCAL_API_BASE', str(server.make_url('/v1')))
        oversized = enqueue('x' * 200)
        await team_chat.step()
        assert db.one('SELECT status FROM team_turns WHERE id=?', (oversized,))['status'] == 'failed'
        enqueue('small')
        await team_chat.step()
    assert len(probes) == 2 and len(requests) == 1
    assert requests[0]['model'] == 'loaded' and requests[0]['messages'] == [{'role': 'user', 'content': 'small'}]

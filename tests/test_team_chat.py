import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from app import config, control, db, llm, team_chat, usage_meter, web as auth


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'DB_PATH', tmp_path / 'db.sqlite')
    monkeypatch.setattr(db, '_conn', None)
    team_chat.init()
    db.save_bot({'id': 'writer', 'name': 'Penulis', 'persona': 'Jawab singkat.', 'backend': 'online', 'model': 'test-model', 'tools': []})
    app = web.Application(middlewares=[control.errors, auth.auth_mw])
    app.add_routes(team_chat.routes)
    yield TestServer(app)
    db.conn().close()


PATH = '/api/groups/team/messages'


@pytest.mark.asyncio
async def test_group_only_shares_room_and_rejects_tool_calls(room, monkeypatch):
    db.add_message(db.chat_for('writer', 'web', 'owner')['id'], 'user', 'private chat')
    seen = []

    async def model(context, *, model, prio):
        assert llm.active_backend() == 'online' and model == 'test-model'
        assert usage_meter.actor.get() == 'writer'
        seen.append([m['content'] for m in context])
        return {'content': 'Balasan teks', 'tool_calls': [] if len(seen) == 1 else [{'name': 'run_shell'}]}

    monkeypatch.setattr(llm, 'chat', model)
    async with TestClient(room) as client:
        payload = {'target': 'writer', 'text': 'Pertanyaan pertama'}
        assert (await client.get(PATH)).status == 401
        assert (await client.post(PATH, json=payload)).status == 401
        headers = {'Cookie': auth.COOKIE + '=' + auth.make_token()}
        assert (await client.post(PATH, headers={**headers, 'Origin': 'https://example.org'}, json=payload)).status == 403
        assert (await client.post(PATH, headers=headers, json={**payload, 'text': 'x'*32768})).status == 413
        for data in [[], {**payload, 'target': 'nobody'}, {**payload, 'text': ' '}, {**payload, 'text': 'x'*4001}, {**payload, 'author': 'system'}]:
            assert (await client.post(PATH, headers=headers, json=data)).status == 400
        for prompt in ['Pertanyaan pertama', 'Lanjutkan']:
            assert (await client.post(PATH, headers=headers, json={**payload, 'text': prompt})).status == 202
            assert await team_chat.step()
        rows = (await (await client.get(PATH, headers=headers)).json())['messages']
        assert [(m['author'], m['status']) for m in rows] == [('Anda', 'done'), ('Penulis', 'done'), ('Anda', 'failed'), ('Penulis', 'failed')]
        assert 'Balasan teks' == rows[1]['text'] and 'Balasan teks' != rows[3]['text']
        assert 'Penulis: Balasan teks' in seen[1] and all('private chat' not in msg for turn in seen for msg in turn)
        assert not await team_chat.step()


@pytest.mark.asyncio
async def test_group_does_not_replay_or_switch_harness(room):
    async with TestClient(room) as client:
        headers = {'Cookie': auth.COOKIE + '=' + auth.make_token()}
        payload = {'target': 'writer', 'text': 'first'}
        await client.post(PATH, headers=headers, json=payload)
        db.run("UPDATE team_turns SET status='working'")
        team_chat.interrupt()
        assert not await team_chat.step()
        assert db.one('SELECT status FROM team_turns')['status'] == 'failed'
        await client.post(PATH, headers=headers, json=payload)
        db.set_setting('harness_mode', 'claude')
        assert (await client.post(PATH, headers=headers, json=payload)).status == 400
        assert await team_chat.step()
        assert db.one('SELECT status FROM team_turns ORDER BY id DESC LIMIT 1')['status'] == 'failed'

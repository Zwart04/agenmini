"""Exercise the real web session, subprocess pipes and agent/group transport; no external account."""
import asyncio
import json
import sys

import pytest
import pytest_asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from app import control, db, llm, openrouter_web as oauth, team_chat, web as auth
from test_harnesses import isolated

KEY = 'volatile-bearer-example'
CODE = 'grant-example'
BASE = '/api/openrouter'
MODEL = 'openrouter/free'
HELPER = f'''import json, sys, time
assert sys.argv[1:] == ['web-login']
print(json.dumps({{'url':'https://openrouter.ai/auth?code_challenge=example'}}), flush=True)
code = json.loads(sys.stdin.readline())['code']
if code == 'stall': time.sleep(5)
if code != {CODE!r}:
    print('PRIVATE ERROR: ' + code, file=sys.stderr)
    print(json.dumps({{'error': code}}))
    sys.exit(1)
print(json.dumps({{'key':{KEY!r}}}), flush=True)
'''


@pytest_asyncio.fixture
async def client(isolated, monkeypatch):
    monkeypatch.setattr(oauth, '_lock', asyncio.Lock())
    monkeypatch.setattr(oauth, '_pending', None)
    monkeypatch.setattr(oauth, '_grant', None)
    monkeypatch.setenv('AGENMINI_TEAM_CHAT_ENGINE', 'python')
    monkeypatch.setenv('AGEN_OAUTH_BIN', sys.executable)
    spawn = asyncio.create_subprocess_exec

    async def helper(exe, cmd, **opts):
        assert exe == oauth.native_bins.executable('agenmini-oauth') and cmd == 'web-login'
        return await spawn(sys.executable, '-I', '-c', HELPER, cmd, **opts)

    monkeypatch.setattr(asyncio, 'create_subprocess_exec', helper)
    app = web.Application(middlewares=[control.errors, auth.auth_mw]); app.add_routes(auth.routes)
    app.add_routes(control.routes); app.add_routes(oauth.routes); app.add_routes(team_chat.routes)
    app.on_cleanup.append(oauth.close); team_chat.init()
    async with TestClient(TestServer(app)) as c:
        yield c


def headers():
    return {'Cookie': auth.COOKIE + '=' + auth.make_token()}


async def begin(c, h):
    r = await c.post(BASE + '/start', headers=h, json={}); assert r.status == 200, await r.text()
    login = await r.json(); assert r.headers['Cache-Control'] == 'no-store'
    return {'code': CODE, 'model': MODEL, 'flow': login['flow']}


async def finish(c, h, data):
    r = await c.post(BASE + '/finish', headers=h, json=data); assert r.status == 200, await r.text()
    assert await r.json() == {'connected': True}


@pytest.mark.asyncio
async def test_auth_owner_replay_logout_restore(client):
    h, other = headers(), headers(); assert h != other
    for path in ('/start','/finish','/disconnect'):
        assert (await client.post(BASE+path, json={})).status == 401
        assert (await client.post(BASE+path, headers={**h,'Origin':'https://other.example'}, json={})).status == 403
        assert (await client.post(BASE+path, headers={**h,'Sec-Fetch-Site':'same-site'}, json={})).status == 403
    assert (await client.get(BASE)).status == 401
    assert (await client.post(BASE+'/start', headers={**h,'Host':'external.example'}, json={})).status == 400
    old={'online_base':'https://example.invalid/v1','online_model':'old/model','online_key':'original','llm_backend':'online'}
    for k,v in old.items():db.set_setting(k,v)
    data=await begin(client,h)
    for path in ('/start','/finish','/disconnect'):
        assert (await client.post(BASE+path, headers=other,json=data)).status == 400
    await finish(client,h,data)
    assert (await client.post(BASE+'/start',headers=h,json={})).status == 400
    assert (await client.post(BASE+'/finish',headers=h,json=data)).status == 400
    assert (await client.post(BASE+'/disconnect',headers=other,json={})).status == 400
    settings=await (await client.get('/api/settings',headers=h)).text()
    assert KEY not in settings and CODE not in settings and 'original' not in settings
    assert CODE not in str(db.q('SELECT * FROM settings')) and KEY not in str(db.q('SELECT * FROM settings'))
    assert (await client.post('/api/logout',headers=other,json={})).status == 200 and oauth.connected()
    assert (await client.post('/api/logout',headers=h,json={})).status == 200
    state=await (await client.get(BASE,headers=other)).json(); assert state['active'] and not state['connected']
    assert not (await (await client.get('/api/runtime',headers=other)).json())['ready']
    with pytest.raises(ValueError, match='Hubungkan ulang'):oauth.credentials()
    assert (await client.post(BASE+'/disconnect',headers=other,json={})).status == 200
    assert all(db.setting(k)==v for k,v in old.items())


@pytest.mark.asyncio
async def test_expired_or_malformed_exchange_cannot_change_credentials(client, monkeypatch):
    h=headers(); prev=db.setting('llm_backend');data=await begin(client,h)
    r=await client.post(BASE+'/finish',headers=h,json={**data,'code':'denied-private-value'})
    assert r.status==400 and 'denied-private-value' not in await r.text() and not oauth.connected()
    assert db.setting('llm_backend')==prev
    monkeypatch.setattr(oauth,'LOGIN_TTL',0.6)
    data=await begin(client,h); child=oauth._pending.proc
    assert (await client.post(BASE+'/finish',headers=h,json={**data,'code':'stall'})).status==400
    assert child.returncode is not None and not oauth.connected() and oauth._pending is None
    await begin(client,h);child=oauth._pending.proc
    await asyncio.wait_for(child.wait(),2)
    assert oauth._pending is None
    monkeypatch.setattr(oauth,'KEY_TTL',0.05)
    await finish(client,h,await begin(client,h)); await asyncio.sleep(0.07)
    assert oauth._grant is None
    monkeypatch.setenv('AGEN_OAUTH_BIN','relative/oauth')
    r=await client.post(BASE+'/start',headers=h,json={}); assert r.status==400 and 'AGEN_OAUTH_BIN' in await r.text()


@pytest.mark.asyncio
async def test_setup_model_selection_chat_and_group_use_fixed_endpoint(client,monkeypatch):
    h=headers();db.set_setting('online_base','https://never.invalid/v1');db.set_setting('online_key','old-credential')
    await finish(client,h,await begin(client,h))
    payload={'source':'online','connection':'openrouter','profile':'blank','harness':'none'}
    assert (await client.post('/api/setup',headers=h,json={**payload,'harness':'claude'})).status==400
    assert (await client.post('/api/setup',headers=h,json=payload)).status==200 and db.setting('setup_complete')=='0'
    seen=[];reply='not verified';http_status=200
    async def serve(request):
        body=await request.json();seen.append(body)
        headers = {'X-Routed-Via':KEY, 'Location':'/unexpected'}
        return web.json_response({'choices':[{'message':{'content':reply}}],'model':body['model']},status=http_status,headers=headers)
    provider=web.Application();provider.router.add_post('/v1/chat/completions',serve)
    async with TestServer(provider) as upstream:
        transport=llm.session()
        class PinnedTransport:
            def post(self,url,**kwargs):
                assert url=='https://openrouter.ai/api/v1/chat/completions'
                assert kwargs['allow_redirects'] is False and kwargs['headers']=={'Authorization':'Bearer '+KEY}
                return transport.post(upstream.make_url('/v1/chat/completions'),**kwargs)
        monkeypatch.setattr(llm,'session',PinnedTransport)
        for answer,ok in [('not verified',False),('AGEN_OK',True)]:
            reply=answer
            r=await client.post('/api/ai/test',headers=h,json={'backend':'openrouter'});assert r.status==200,await r.text()
            result=await r.json();assert result['ok']==ok and KEY not in str(result)
            assert (db.setting('setup_complete')=='1')==ok
        # Select the connection even when not global; ensure real agent and room respect the selected bot/model.
        db.set_setting('llm_backend','online');bid='orchestrator';model_path='/api/chat-models/'+bid
        r=await client.get(model_path+'?backend=openrouter',headers=h);assert (await r.json())['models'][0]['id']==MODEL
        r=await client.post(model_path,headers=h,json={'backend':'openrouter','model':MODEL});assert r.status==200,await r.text()
        reply='Balasan dari OpenRouter.'
        r=await client.post('/api/chat/'+bid,headers=h,json={'text':'Beri salam singkat.'});events=[json.loads(line) for line in (await r.text()).splitlines()]
        assert any(ev['type']=='done' and ev['data']['text']==reply for ev in events), events
        assert seen[-1]['model']==MODEL
        r=await client.post('/api/bots',headers=h,json={'id':'writer','name':'Penulis','backend':'openrouter','model':'example/writer'});assert r.status==200,await r.text()
        r=await client.post('/api/groups/team/messages',headers=h,json={'target':'writer','text':'Halo grup.'});assert r.status==202
        assert await team_chat.step() and db.one('SELECT reply FROM team_turns')['reply']==reply
        assert seen[-1]['model']=='example/writer'
        for http_status,reply in [(302,'private-provider-body'),(401,'private-provider-body'),(200,KEY)]:
            r=await client.post('/api/ai/test',headers=h,json={'backend':'openrouter'});msg=await r.text()
            assert r.status==400 and 'private-provider-body' not in msg and KEY not in msg
        assert all(KEY not in json.dumps(body) for body in seen)
        chat=db.chat_for(bid,'web','web');assert KEY not in db.export_chat(chat['id'])

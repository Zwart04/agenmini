import asyncio
import json
import time
import pytest
from app import agent, db, permissions, tools
from test_harnesses import isolated


@pytest.mark.parametrize('data', [{'ok':'false'}, {'ok':1}, {}, ['ok']])
def test_approval_requires_json_boolean(data):
    with pytest.raises(ValueError): permissions.decision(data)


@pytest.mark.asyncio
@pytest.mark.parametrize('change', ['remove_tool','disable_bot','archive_chat','none'])
async def test_pending_request_uses_current_authority_once(isolated, monkeypatch, change):
    runs = []
    async def read(ctx, path):
        runs.append((ctx.chat['id'], path)); await asyncio.sleep(0); return 'ok'
    monkeypatch.setattr(tools.REGISTRY['read_file'], 'fn', read)
    db.save_bot({'id':'reader','name':'Reader','tools':['read_file']})
    chat = db.chat_for('reader','tg','100')
    aid = db.run('INSERT INTO approvals(chat_id,bot_id,tool,args,reason,created_at) VALUES(?,?,?,?,?,?)',
                 (chat['id'],'reader','read_file',json.dumps({'path':'note.txt'}),'Review',time.time()))
    if change=='remove_tool': db.save_bot({'id':'reader','tools':[]})
    elif change=='disable_bot': db.save_bot({'id':'reader','active':0})
    elif change=='archive_chat': db.run('UPDATE chats SET archived=1 WHERE id=?',(chat['id'],))
    await asyncio.gather(agent.resolve_approval(aid,True),agent.resolve_approval(aid,True))
    assert runs == ([(chat['id'],'note.txt')] if change=='none' else [])
    assert db.one('SELECT status FROM approvals WHERE id=?',(aid,))['status'] == ('diizinkan' if runs else 'ditolak')

"""Owner's shared text room. One addressed bot, no tools or private chat history."""
import asyncio
import time

from aiohttp import web
from . import db, harnesses, llm, native_chat, usage_meter

routes = web.RouteTableDef()


def init():
    db.run('''CREATE TABLE IF NOT EXISTS team_turns (
        id INTEGER PRIMARY KEY, target TEXT NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'queued', reply TEXT NOT NULL DEFAULT '',
        created REAL NOT NULL, finished REAL)''')
    db.run('CREATE INDEX IF NOT EXISTS team_queue ON team_turns(status,id)')


def messages(rows):
    events = []
    for row in rows:
        turn = str(row['id'])
        events.append((row['created'], row['id'], 0, dict(id=turn+':user', author='Anda', target=row['name'], text=row['text'], status=row['status'])))
        if row['finished'] is not None:
            events.append((row['finished'], row['id'], 1, dict(id=turn+':bot', author=row['name'], target='', text=row['reply'], status=row['status'])))
    return [event for *_, event in sorted(events)]


@routes.get('/api/groups/team/messages')
async def history(request):
    rows = db.q('SELECT * FROM team_turns ORDER BY id DESC LIMIT 50')
    members = db.q('SELECT id,name FROM bots WHERE active=1 ORDER BY created_at')
    return web.json_response({'messages': messages(rows), 'members': members}, headers={'Cache-Control': 'no-store'})


@routes.post('/api/groups/team/messages')
async def send(request):
    # The app also accepts large image uploads, but this endpoint is text-only.
    data = await request.clone(client_max_size=32 * 1024).json()
    if not isinstance(data, dict) or set(data) != {'target', 'text'}:
        raise ValueError('Pilih satu bot dan isi pesan teks.')
    text, target = data['text'], data['target']
    if not isinstance(text, str) or not text.strip() or len(text) > 4000 or not isinstance(target, str):
        raise ValueError('Pesan harus berupa teks 1–4000 karakter dengan satu penerima.')
    bot = db.one('SELECT name FROM bots WHERE id=? AND active=1', (target,))
    if not bot:
        raise ValueError('Pilih bot aktif.')
    if harnesses.external():
        raise ValueError('Runtime eksternal hanya untuk chat langsung. Pilih harness bawaan untuk grup.')
    if db.one("SELECT count(*) AS n FROM team_turns WHERE status='queued'")['n'] >= 30:
        raise ValueError('Antrean grup penuh; tunggu jawaban sebelumnya.')
    tid = db.run('INSERT INTO team_turns(target,name,text,created) VALUES(?,?,?,?)', (target, bot['name'], text.strip(), time.time()))
    return web.json_response({'id': tid}, status=202)


def interrupt():
    db.run("UPDATE team_turns SET status='failed',reply=?,finished=? WHERE status='working'",
           ('Jawaban terputus. Pesan tidak dikirim ulang otomatis.', time.time()))


async def step():
    row = db.one("SELECT * FROM team_turns WHERE status='queued' ORDER BY id LIMIT 1")
    if not row:
        return False
    db.run("UPDATE team_turns SET status='working' WHERE id=?", (row['id'],))
    try:
        bot = db.bot(row['target'])
        if not bot or not bot['active'] or harnesses.external():
            reply, status = 'Bot tidak aktif atau harness sudah berubah. Pesan tidak dikirim.', 'failed'
        else:
            context = []
            if db.setting('harness_mode') not in ('none', 'minimal'):
                context.append({'role': 'system', 'content': f"Anda {row['name']}. {bot['persona']}\nJawab sebagai anggota grup. Tidak ada alat yang tersedia."})
            # Context includes only messages visible in the room, never private bot conversations.
            previous = db.q("SELECT * FROM team_turns WHERE id<? AND status='done' ORDER BY id DESC LIMIT 4", (row['id'],))
            token = llm.backend_context.set(bot.get('backend') or '')
            actor = usage_meter.actor.set(bot['id'])
            try:
                async with asyncio.timeout(300):
                    model = bot.get('model') or None
                    target = native_chat.route(model)
                    if target is not None:
                        # Queue timestamps may interleave. Small-model templates
                        # need complete user/assistant exchanges in turn order.
                        for turn in reversed(previous):
                            context.extend(({'role': 'user', 'content': 'Anda: ' + turn['text'][:800]},
                                            {'role': 'assistant', 'content': turn['name'] + ': ' + turn['reply'][:800]}))
                    else:
                        for msg in messages(previous):
                            context.append({'role': 'user' if msg['target'] else 'assistant', 'content': msg['author'] + ': ' + msg['text'][:800]})
                    context.append({'role': 'user', 'content': row['text']})
                    if target is not None:
                        result = await native_chat.infer(target, context)
                    else:
                        result = await llm.chat(context, model=model, prio=llm.PRIO_TASK)
            finally:
                usage_meter.actor.reset(actor)
                llm.backend_context.reset(token)
            reply = result['content'].strip()[:6000]
            if not reply or result.get('tool_calls'):
                raise ValueError('Expected text only')
            status = 'done'
    except native_chat.NativeChatError as exc:
        reply, status = str(exc), 'failed'
    except Exception:
        # Provider exceptions may contain credentials or a URL. Never persist them in the room.
        reply, status = 'Tidak ada jawaban teks. Periksa koneksi model lalu kirim lagi.', 'failed'
    db.run('UPDATE team_turns SET reply=?,status=?,finished=? WHERE id=?', (reply, status, time.time(), row['id']))
    return True

"""The native Telegram engine is opt-in, bounded, and never widens callback scope."""
import asyncio
import json
import time
import pytest
from app import native_telegram, telegram
from test_harnesses import isolated


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.closed = False

    async def call(self, method, params=None):
        self.calls.append((method, params or {}))
        if method == "sendMessage":
            return {"message_id": 1}
        return {"seen": method}

    async def download(self, file_id):
        self.calls.append(("download", {"file_id": file_id}))
        return b"bytes"

    async def upload(self, chat_id, data, filename, kind, caption="", parse_mode=""):
        self.calls.append(("upload", {"chat_id": str(chat_id), "filename": filename, "kind": kind}))
        return {"message_id": 2}

    async def close(self):
        self.closed = True


def callback(chat_id, data, user_id=7):
    return {"id": "cb", "from": {"id": user_id}, "data": data,
            "message": {"chat": {"id": chat_id}, "message_id": 5}}


def refusal_calls(transport):
    return [params for method, params in transport.calls
            if method == "answerCallbackQuery" and params.get("text") == "Tidak diizinkan"]


def test_engine_is_python_by_default_and_rejects_unknown(monkeypatch):
    monkeypatch.delenv("AGENMINI_TELEGRAM_ENGINE", raising=False)
    assert native_telegram.engine() == "python"
    monkeypatch.setenv("AGENMINI_TELEGRAM_ENGINE", "native")
    assert native_telegram.engine() == "native"
    monkeypatch.setenv("AGENMINI_TELEGRAM_ENGINE", "loopback")
    with pytest.raises(native_telegram.TelegramError):
        native_telegram.engine()


def test_missing_binary_fails_closed(monkeypatch):
    monkeypatch.setenv("AGEN_TELEGRAM_BIN", "/definitely/absent/agenmini-telegram")
    with pytest.raises(native_telegram.TelegramError):
        asyncio.run(native_telegram.Transport("123:abc").start())


@pytest.mark.asyncio
async def test_calls_route_through_the_transport_and_drop_none():
    transport = FakeTransport()
    bot = telegram.TgBot("token")
    bot.transport = transport
    assert await bot.call("getMe", offset=None, timeout=5) == {"seen": "getMe"}
    assert transport.calls == [("getMe", {"timeout": 5})]
    assert await bot.download("fid") == b"bytes"
    await bot.send_bytes("100", b"data", "a.bin")
    assert transport.calls[-1] == ("upload", {"chat_id": "100", "filename": "a.bin", "kind": "document"})


@pytest.mark.asyncio
async def test_shutdown_reaps_native_workers():
    transport = FakeTransport()
    bot = telegram.TgBot("token")
    bot.transport = transport
    telegram._running["token"] = bot
    try:
        await telegram.shutdown()
        assert telegram._running == {}
        assert transport.closed is True
    finally:
        telegram._running.clear()


@pytest.mark.asyncio
async def test_callback_buttons_are_scoped_to_their_own_chat(isolated, monkeypatch):
    from app import agent, db, tools
    db.set_setting("tg_user_ids", json.dumps(["7"]))
    db.save_bot({"id": "reader", "name": "Reader", "tools": ["read_file"]})
    own = db.chat_for("reader", "tg", "100")
    other = db.chat_for("reader", "tg", "200")
    own_message = db.add_message(own["id"], "assistant", "hello")
    approval = db.run("INSERT INTO approvals(chat_id,bot_id,tool,args,reason,created_at) VALUES(?,?,?,?,?,?)",
                      (own["id"], "reader", "read_file", json.dumps({"path": "note.txt"}), "Review", time.time()))
    seen = {}
    async def feedback(message_id, good, note=""):
        seen["feedback"] = (message_id, good)
    async def resolve(approval_id, ok, on_event=None):
        seen["resolve"] = (approval_id, ok)
        return {"text": "ok"}
    monkeypatch.setattr(agent, "feedback", feedback)
    monkeypatch.setattr(agent, "resolve_approval", resolve)
    transport = FakeTransport()
    bot = telegram.TgBot("token")
    bot.transport = transport

    await bot.on_callback(callback("200", f"fb:{own_message}:1"))
    assert refusal_calls(transport) and "feedback" not in seen  # foreign chat cannot rate
    await bot.on_callback(callback("100", f"fb:{own_message}:1"))
    assert seen.get("feedback") == (own_message, True)

    await bot.on_callback(callback("200", f"ap:{approval}:1"))
    assert len(refusal_calls(transport)) == 2 and "resolve" not in seen  # foreign chat cannot approve
    await bot.on_callback(callback("100", f"ap:{approval}:1"))
    assert seen.get("resolve") == (approval, True)

    await bot.on_callback(callback("100", "learn:999999"))
    assert len(refusal_calls(transport)) == 3  # unknown message id is refused, not trusted

    # Same Telegram user/chat, different dedicated bot: approval and history stay private.
    other_bot = telegram.TgBot('unused', fixed_bot='other')
    other_bot.transport = FakeTransport()
    seen.clear()
    for action in (f'ap:{approval}:1', f'fb:{own_message}:1', f'unduh:{own["id"]}'):
        await other_bot.on_callback(callback('100', action))
    assert not seen
    assert [name for name, _ in other_bot.transport.calls] == ['answerCallbackQuery'] * 3


@pytest.mark.asyncio
async def test_cancelled_pipe_write_releases_request(monkeypatch):
    from types import SimpleNamespace
    bridge = native_telegram.Transport('unused')
    bridge.proc = SimpleNamespace(returncode=None)
    started = asyncio.Event()
    async def blocked(_payload):
        started.set(); await asyncio.Event().wait()
    monkeypatch.setattr(bridge, '_send', blocked)
    task = asyncio.create_task(bridge.call('getMe'))
    await started.wait(); task.cancel()
    with pytest.raises(asyncio.CancelledError): await task
    assert not bridge._pending


@pytest.mark.asyncio
async def test_ambiguous_send_never_replayed():
    bot = telegram.TgBot('unused'); attempts = []
    async def uncertain(method, **fields):
        attempts.append(method); raise native_telegram.TelegramError('timeout', True)
    bot.call = uncertain
    with pytest.raises(native_telegram.TelegramError): await bot.send('100', 'Test')
    assert attempts == ['sendMessage']


@pytest.mark.asyncio
async def test_cancel_command_never_reaches_model(isolated, monkeypatch):
    bot = telegram.TgBot('unused')
    bot.transport = FakeTransport()
    monkeypatch.setattr(telegram, 'is_allowed', lambda *_: True)
    async def unexpected(*_): pytest.fail('Cancel command reached model')
    monkeypatch.setattr(bot, 'run_turn', unexpected)
    await bot.on_message({'chat':{'id':100},'from':{'id':7},'text':'/batal'})


@pytest.mark.asyncio
async def test_busy_poller_stops_all_inflight_handlers():
    bot = telegram.TgBot('unused'); busy = asyncio.Event(); hold = asyncio.Event(); stopped = []
    async def call(method, **params):
        if method == 'getUpdates': return [{'update_id': n} for n in range(8)]
        return {}
    async def handle(update):
        if update['update_id'] == 3: busy.set()
        try: await hold.wait()
        finally: stopped.append(update['update_id'])
    bot.call, bot.handle = call, handle
    bot.task = asyncio.create_task(bot.poll())
    try:
        await asyncio.wait_for(busy.wait(), 2)
        assert bot.offset == 4
    finally: await telegram._stop(bot)
    assert sorted(stopped) == list(range(4))
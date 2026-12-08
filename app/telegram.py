"""Bot Telegram (long polling: VPS tidak perlu membuka port untuk ini).

Privat: hanya chat yang sudah mengirim /kode <kode-pasangan> yang dilayani.
Token utama melayani semua bot (pindah dengan /bot); bot yang punya token sendiri tampil sebagai bot terpisah.
"""
import asyncio
import secrets
import html
import json
import re
import time

import aiohttp

from . import agent, db, hub, llm, memory, native_telegram
from .bench import pretty

API = "https://api.telegram.org/bot{token}/{method}"


def md_to_html(text: str) -> str:
    """Markdown sederhana → HTML Telegram."""
    parts = re.split(r"(```[\s\S]*?```)", text or "")
    out = []
    for p in parts:
        if p.startswith("```") and p.endswith("```"):
            body = re.sub(r"^```[\w-]*\n?", "", p)[:-3]
            out.append(f"<pre>{html.escape(body)}</pre>")
            continue
        s = html.escape(p)
        s = re.sub(r"^(\s*)[-*]\s+", r"\1• ", s, flags=re.M)  # daftar "- x" → "• x"
        s = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", s)
        s = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<i>\1</i>", s)
        s = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
        s = re.sub(r"^#{1,6}\s*(.+)$", r"<b>\1</b>", s, flags=re.M)
        out.append(s)
    return "".join(out)


def friendly(text: str) -> str:
    """Nama alat (web_search) → nama ramah (Mencari di web) untuk tampilan."""
    from .tools import REGISTRY
    for t in REGISTRY.values():
        text = text.replace(t.name, t.label)
    return re.sub(r"(\d)\s*-\s*(\d)", r"\1 sampai \2", text)


def split_text(text: str, n: int = 3800) -> list[str]:
    chunks = []
    while len(text) > n:
        cut = text.rfind("\n", 0, n)
        cut = cut if cut > n // 2 else n
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    chunks.append(text)
    return chunks


def _ids(key: str) -> set[str]:
    try:
        return {str(x).strip() for x in json.loads(db.setting(key) or "[]") if str(x).strip()}
    except Exception:
        return set()


def allowed() -> set[str]:
    """Chat yang terhubung lewat /kode (cara cadangan)."""
    return _ids("tg_allowed")


def user_ids() -> set[str]:
    """User ID Telegram yang boleh memakai semua bot (didapat dari @userinfobot)."""
    return _ids("tg_user_ids")


def find_bot(q: str) -> dict | None:
    """Cari bot dari id atau namanya (tidak peka huruf besar/kecil)."""
    q = (q or "").strip().lower()
    return db.bot(q) or next((b for b in db.bots() if b["name"].lower() == q), None)


def is_allowed(user_id, chat_id) -> bool:
    return str(user_id) in user_ids() or str(chat_id) in allowed()


async def _get_me(token: str) -> dict:
    """Validate a candidate token: native worker when selected, otherwise one request."""
    if native_telegram.engine() == 'native':
        return await native_telegram.get_me(token)
    async with llm.session().get(API.format(token=token, method="getMe"),
                                 allow_redirects=False, timeout=aiohttp.ClientTimeout(total=15)) as r:
        info = await r.json(content_type=None)
    if not info.get("ok"):
        raise RuntimeError(info.get("description", "token ditolak"))
    return info["result"]


class TgBot:
    def __init__(self, token: str, fixed_bot: str | None = None):
        self.token = token
        self.fixed_bot = fixed_bot  # None = token utama
        self.offset = 0
        self.locks: dict[str, asyncio.Lock] = {}
        self.me = {}
        self.stopped = False
        self.transport = None   # None = aiohttp Python engine; else a native worker
        self.task: asyncio.Task | None = None
        self.handlers: set[asyncio.Task] = set()

    async def call(self, method: str, **params):
        params = {k: v for k, v in params.items() if v is not None}
        if self.transport is not None:
            return await self.transport.call(method, params)
        for attempt in range(3):
            try:
                async with llm.session().post(API.format(token=self.token, method=method), json=params,
                                              allow_redirects=False, timeout=aiohttp.ClientTimeout(total=70)) as r:
                    data = await r.json(content_type=None)
                if data.get("ok"):
                    return data["result"]
                if data.get("error_code") == 429:
                    delay = data.get('parameters', {}).get('retry_after', 3)
                    if type(delay) is not int or not 0 <= delay <= 30: break
                    await asyncio.sleep(delay)
                    continue
                if not (data.get('ok') is False and 400 <= data.get('error_code', 0) < 500):
                    raise native_telegram.TelegramError('Jawaban Telegram tidak pasti.', True)
                raise RuntimeError('Permintaan ditolak Telegram.')
            except (aiohttp.ClientError, TimeoutError, ValueError):
                if method not in ('getUpdates','getFile','getMe'): break
                if attempt < 2: await asyncio.sleep(2)
        raise native_telegram.TelegramError('Telegram tidak bisa dihubungi.', True)

    async def send(self, chat_id, text: str, buttons=None, reply_to=None):
        last = None
        chunks = split_text(text)
        for i, c in enumerate(chunks):
            markup = {"inline_keyboard": buttons} if buttons and i == len(chunks) - 1 else None
            try:
                last = await self.call("sendMessage", chat_id=chat_id, text=md_to_html(c), parse_mode="HTML",
                                       reply_markup=markup, disable_web_page_preview=True, reply_to_message_id=reply_to)
            except RuntimeError as e:
                if getattr(e, "transport", False):
                    raise  # ambiguous: an HTML fallback could send the message twice
                last = await self.call("sendMessage", chat_id=chat_id, text=c, reply_markup=markup,
                                       disable_web_page_preview=True)
        return last

    async def edit(self, chat_id, message_id, text: str, buttons=None, plain=False):
        markup = {"inline_keyboard": buttons} if buttons else None
        try:
            if plain:
                await self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text[:4000],
                                reply_markup=markup, disable_web_page_preview=True)
            else:
                await self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=md_to_html(text)[:4090],
                                parse_mode="HTML", reply_markup=markup, disable_web_page_preview=True)
        except RuntimeError as e:
            if "not modified" in str(e):
                return
            if not plain and not getattr(e, "transport", False):
                await self.edit(chat_id, message_id, text, buttons, plain=True)

    def _owns_message(self, message_id, chat_id) -> bool:
        """A button may only act on a message in this bot's own Telegram chat."""
        try:
            return bool(db.one("SELECT m.id FROM messages m JOIN chats c ON c.id=m.chat_id "
                               "WHERE m.id=? AND m.role='assistant' AND c.channel='tg' AND c.ext_id=? "
                               "AND (? IS NULL OR c.bot_id=?)", (int(message_id), str(chat_id), self.fixed_bot, self.fixed_bot)))
        except (TypeError, ValueError):
            return False

    def _owns_approval(self, approval_id, chat_id) -> bool:
        try:
            return bool(db.one("SELECT a.id FROM approvals a JOIN chats c ON c.id=a.chat_id "
                               "WHERE a.id=? AND a.status='menunggu' AND a.bot_id=c.bot_id AND c.channel='tg' AND c.ext_id=? "
                               "AND (? IS NULL OR c.bot_id=?)", (int(approval_id), str(chat_id), self.fixed_bot, self.fixed_bot)))
        except (TypeError, ValueError):
            return False

    def bot_for_chat(self, chat_id) -> dict:
        if self.fixed_bot:
            return db.bot(self.fixed_bot)
        bid = db.setting(f"tg_bot:{chat_id}") or db.setting("telegram_default_bot") or "orchestrator"
        return db.bot(bid) or db.bots(active_only=True)[0]

    # ---------- pembaruan masuk ----------

    async def poll(self):
        try:
            self.me = await self.call("getMe")
            await self.call("setMyCommands", commands=[
                {"command": "bot", "description": "Daftar bot dan pindah bot"},
                {"command": "tokenbot", "description": "Beri bot akun Telegram sendiri"},
                {"command": "model", "description": "Pilih model AI percakapan"},
                {"command": "laporan", "description": "Laporan proyek: on, off atau sekarang"},
                {"command": "baru", "description": "Mulai percakapan baru"},
                {"command": "riwayat", "description": "Riwayat percakapan: lanjutkan atau unduh"},
                {"command": "ingatan", "description": "Lihat ingatan"},
                {"command": "skill", "description": "Lihat skill yang dipelajari"},
                {"command": "jadwal", "description": "Lihat jadwal"},
                {"command": "status", "description": "Status server & model"},
                {"command": "bantuan", "description": "Bantuan"},
            ])
        except Exception:
            print('[telegram] token ditolak atau layanan tidak terhubung.')
            return
        print(f"[telegram] aktif sebagai @{self.me.get('username')}")
        while not self.stopped:
            try:
                ups = await self.call("getUpdates", offset=self.offset, timeout=50, limit=8,
                                      allowed_updates=["message", "callback_query"])
                for u in ups:
                    while len(self.handlers) >= 4:
                        await asyncio.wait(self.handlers, return_when=asyncio.FIRST_COMPLETED)
                    self.offset = u["update_id"] + 1
                    task = asyncio.create_task(self.handle(u))
                    self.handlers.add(task)
                    task.add_done_callback(self.handlers.discard)
            except Exception as e:
                if "Conflict" in str(e):
                    await asyncio.sleep(10)
                else:
                    await asyncio.sleep(5)

    async def handle(self, u: dict):
        try:
            if "callback_query" in u:
                await self.on_callback(u["callback_query"])
            elif "message" in u:
                await self.on_message(u["message"])
        except Exception:
            print('[telegram] pembaruan gagal diproses.')  # HTTP errors can include a bot-token URL.

    async def on_message(self, m: dict):
        chat_id = str(m["chat"]["id"])
        uid = str((m.get("from") or {}).get("id", ""))
        text = (m.get("text") or m.get("caption") or "").strip()
        if not is_allowed(uid, chat_id):
            code = db.setting("pair_code")
            if text.startswith("/kode") and code and text.split()[-1] == code:
                db.set_setting("tg_user_ids", json.dumps(sorted(user_ids() | {uid})))
                await self.send(chat_id, f"Terhubung. User ID {uid} sekarang diizinkan. Ketik /bantuan untuk mulai.")
            else:
                await self.send(chat_id, (
                    f"Bot ini privat.\n\nUser ID Telegram Anda: `{uid}`\n"
                    "Kalau Anda pemiliknya, masukkan User ID ini di web (menu Pengaturan, bagian Telegram), "
                    "atau jalankan di VPS: agen izinkan " + uid))
            return
        pending = db.setting(f"tg_correction:{chat_id}")
        if pending and text and not text.startswith("/"):
            if not self._owns_message(pending, chat_id):
                db.set_setting(f"tg_correction:{chat_id}", "")
                await self.send(chat_id, 'Koreksi tidak berlaku di percakapan ini.')
                return
            await agent.feedback(int(pending), False, text)
            db.set_setting(f"tg_correction:{chat_id}", "")
            await self.send(chat_id, "Koreksi tersimpan dan akan dipakai pada tugas berikutnya. Ini tidak mengubah bobot model.")
            return
        images = []
        file_id = None
        if m.get("photo"):
            file_id = m["photo"][-1]["file_id"]  # ukuran terbesar
        elif (m.get("document") or {}).get("mime_type", "").startswith("image/"):
            file_id = m["document"]["file_id"]
        if file_id:
            try:
                images.append(await self.download(file_id))
            except Exception as e:
                await self.send(chat_id, f"Gambar gagal diunduh dari Telegram: {e}")
                return
        elif m.get("voice") or m.get("audio") or m.get("video") or m.get("video_note"):
            await self.send(chat_id, "Maaf, saya belum bisa mendengar suara atau menonton video. Kirim sebagai teks atau gambar ya.")
            return
        elif m.get("document"):
            await self.send(chat_id, "Untuk sekarang saya bisa membaca teks dan gambar. Berkas jenis ini belum bisa saya buka.")
            return
        if not text and not images:
            await self.send(chat_id, "Untuk sekarang saya bisa membaca teks dan gambar.")
            return
        if text.startswith("/") and not images:
            if await self.command(chat_id, text, m):
                return
        lock = self.locks.setdefault(chat_id, asyncio.Lock())
        if lock.locked():
            await self.send(chat_id, "Masih mengerjakan pesan sebelumnya, pesan ini masuk antrean.")
        async with lock:
            await self.run_turn(chat_id, text, images)

    async def download(self, file_id: str) -> bytes:
        if self.transport is not None:
            return await self.transport.download(file_id)
        info = await self.call("getFile", file_id=file_id)
        if info.get("file_size", 0) > 20_000_000:
            raise RuntimeError("gambar lebih dari 20 MB")
        url = f"https://api.telegram.org/file/bot{self.token}/{info['file_path']}"
        async with llm.session().get(url, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=60)) as r:
            if r.status != 200:
                raise RuntimeError(f"status {r.status}")
            data = bytearray()
            async for chunk in r.content.iter_chunked(64*1024):
                if len(data)+len(chunk) > native_telegram.MAX_MEDIA: raise RuntimeError('Gambar terlalu besar.')
                data.extend(chunk)
            return bytes(data)

    async def _upload(self, chat_id, data: bytes, filename: str, kind: str,
                      caption: str = "", fallback_document: bool = False):
        """Kirim bytes sebagai foto atau dokumen; foto yang ditolak dicoba ulang sebagai dokumen."""
        if self.transport is not None:
            try:
                await self.transport.upload(chat_id, data, filename, kind, caption=caption)
            except native_telegram.TelegramError as e:
                if kind != "photo" or not fallback_document or e.transport:
                    raise
                await self.transport.upload(chat_id, data, filename, "document", caption=caption)
            return
        form = aiohttp.FormData()
        form.add_field("chat_id", str(chat_id))
        if caption:
            form.add_field("caption", caption[:1000])
        form.add_field(kind, data, filename=filename)
        method = "sendPhoto" if kind == "photo" else "sendDocument"
        async with llm.session().post(API.format(token=self.token, method=method), data=form,
                                      allow_redirects=False, timeout=aiohttp.ClientTimeout(total=120)) as r:
            answer = await r.json(content_type=None)
        if answer.get('ok') is False and answer.get('error_code') == 400 and kind == 'photo' and fallback_document:
            form = aiohttp.FormData()
            form.add_field("chat_id", str(chat_id))
            if caption:
                form.add_field("caption", caption[:1000])
            form.add_field("document", data, filename=filename)
            async with llm.session().post(API.format(token=self.token, method="sendDocument"), data=form,
                                          allow_redirects=False, timeout=aiohttp.ClientTimeout(total=120)) as r:
                answer = await r.json(content_type=None)
        if not answer.get("ok"):
            raise RuntimeError('Berkas ditolak Telegram.')

    async def send_file(self, chat_id, rel_path: str, caption: str = ""):
        """Kirim berkas dari folder kerja: gambar sebagai foto, selain itu sebagai dokumen."""
        from . import vision
        path = vision.work_path(rel_path)
        with path.open('rb') as source:
            data = source.read(native_telegram.MAX_MEDIA + 1)
        if len(data) > native_telegram.MAX_MEDIA: raise RuntimeError('Berkas Telegram melebihi 20 MiB.')
        is_img = path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif") and len(data) < 9_000_000
        await self._upload(chat_id, data, path.name, "photo" if is_img else "document",
                           caption=caption, fallback_document=is_img)

    async def send_bytes(self, chat_id, data: bytes, filename: str, caption: str = ""):
        await self._upload(chat_id, data, filename, "document", caption=caption)

    async def run_turn(self, chat_id: str, text: str, images: list | None = None):
        bot = self.bot_for_chat(chat_id)
        status_msg = await self.call("sendMessage", chat_id=chat_id, text=f"{bot['name']}: berpikir…")
        mid = status_msg["message_id"]
        state = {"status": "Berpikir…", "draft": "", "last_edit": 0.0, "done": False}

        async def typing():
            while not state["done"]:
                try:
                    await self.call("sendChatAction", chat_id=chat_id, action="typing")
                except Exception:
                    pass
                await asyncio.sleep(5)

        async def refresh(force=False):
            if time.time() - state["last_edit"] < (1.2 if force else 2.5):
                return
            state["last_edit"] = time.time()
            body = f"{bot['name']}: {state['status']}"
            if state["draft"]:
                body = state["draft"][-3500:] + " ▌"
            await self.edit(chat_id, mid, body, plain=True)

        async def on_event(kind, data):
            if kind == "status":
                state["status"], state["draft"] = data, ""
                await refresh(force=True)
            elif kind == "token":
                state['draft'] = (state['draft'] + data)[-3500:]
                await refresh()
            elif kind == "approval":
                pass

        typer = asyncio.create_task(typing())
        try:
            res = await agent.Turn(bot, "tg", chat_id, on_event).run(text, images=images or None)
        finally:
            state["done"] = True
            typer.cancel()
            await asyncio.gather(typer, return_exceptions=True)
        await self.finish(chat_id, mid, res)

    async def finish(self, chat_id, status_mid, res: dict):
        text = res.get("text", "")
        if res.get("approval"):
            buttons = [[{"text": "Izinkan", "callback_data": f"ap:{res['approval']}:1"},
                        {"text": "Tolak", "callback_data": f"ap:{res['approval']}:0"}]]
        elif res.get("message_id"):
            buttons = [[{"text": "Sesuai", "callback_data": f"fb:{res['message_id']}:1"},
                        {"text": "Koreksi", "callback_data": f"fb:{res['message_id']}:0"}]]
            from . import learning
            if learning.evidence(res.get('meta') or {}):
                buttons.append([{"text": "Simpan cara kerja", "callback_data": f"learn:{res['message_id']}"}])
        else:
            buttons = None
        if len(text) <= 3800:
            await self.edit(chat_id, status_mid, text, buttons)
        else:
            try:
                await self.call("deleteMessage", chat_id=chat_id, message_id=status_mid)
            except Exception:
                pass
            await self.send(chat_id, text, buttons)
        for rel in (res.get("meta") or {}).get("files") or []:
            try:
                await self.send_file(chat_id, rel)
            except Exception:
                await self.send(chat_id, f'Berkas {rel} gagal dikirim. Periksa ukuran berkas dan koneksi Telegram.')

    async def on_callback(self, cq: dict):
        chat_id = str(cq["message"]["chat"]["id"])
        data = cq.get("data", "")
        if not is_allowed(cq.get("from", {}).get("id", ""), chat_id):
            await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Tidak diizinkan")
            return
        kind, _, rest = data.partition(":")
        if kind in ('models', 'model'):
            from . import chat_models
            await self.call('answerCallbackQuery', callback_query_id=cq['id'], text='Memeriksa model…')
            if kind == 'models':
                await self.command(chat_id, '/model ' + rest)
            else:
                raw = db.setting('tg_model_choice:' + rest)
                try:
                    choice = json.loads(raw or '{}')
                    bot = self.bot_for_chat(chat_id)
                    chat = db.chat_for(bot['id'], 'tg', chat_id)
                    if choice.get('chat') != chat['id'] or choice.get('expires', 0) < time.time():
                        raise ValueError('Pilihan sudah kedaluwarsa. Buka /model lagi.')
                    result = await chat_models.select(chat, choice['backend'], choice['model'])
                    db.set_setting('tg_model_choice:' + rest, '')
                    await self.send(chat_id, result['message'])
                except (ValueError, llm.LLMError) as exc: await self.send(chat_id, str(exc))
            return
        if kind == "learn":
            if not self._owns_message(rest, chat_id):
                await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Tidak diizinkan")
                return
            message = await agent.save_verified_skill(int(rest))
            await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Prosedur ditinjau")
            await self.send(chat_id, message)
        elif kind == "fb":
            mid, _, good = rest.partition(':')
            if good not in ('0','1') or not self._owns_message(mid, chat_id):
                await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Tidak diizinkan")
                return
            await agent.feedback(int(mid), good == "1")
            await self.call("answerCallbackQuery", callback_query_id=cq["id"],
                            text="Penilaian tersimpan." if good == "1" else "Kirim koreksinya sebagai pesan berikutnya.")
            if good != "1":
                db.set_setting(f"tg_correction:{chat_id}", mid)
                await self.send(chat_id, "Apa yang salah dan bagaimana jawaban yang benar? Kirim koreksi dalam pesan berikutnya, atau /batal untuk batal.")
            await self.call("editMessageReplyMarkup", chat_id=chat_id, message_id=cq["message"]["message_id"],
                            reply_markup={"inline_keyboard": []})
        elif kind == "ap":
            aid, _, ok = rest.partition(':')
            if ok not in ('0','1') or not self._owns_approval(aid, chat_id):
                await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Tidak diizinkan")
                return
            await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Diizinkan" if ok == "1" else "Ditolak")
            await self.call("editMessageReplyMarkup", chat_id=chat_id, message_id=cq["message"]["message_id"],
                            reply_markup={"inline_keyboard": []})
            status = await self.call("sendMessage", chat_id=chat_id, text="Menjalankan…" if ok == "1" else "…")
            lock = self.locks.setdefault(chat_id, asyncio.Lock())
            async with lock:
                res = await agent.resolve_approval(int(aid), ok == "1")
            await self.finish(chat_id, status["message_id"], res)
        elif kind == "bot":
            b = db.bot(rest)
            if self.fixed_bot or not b or not b['active']:
                await self.call('answerCallbackQuery', callback_query_id=cq['id'], text='Bot tidak tersedia')
                return
            db.set_setting(f"tg_bot:{chat_id}", rest)
            await self.call("answerCallbackQuery", callback_query_id=cq["id"], text=f"Sekarang: {b['name']}")
            await self.edit(chat_id, cq["message"]["message_id"], f"Sekarang Anda bicara dengan **{b['name']}**.")
        elif kind in ("buka", "unduh"):
            ch = db.one("SELECT * FROM chats WHERE id=?", (int(rest),))
            if not ch or ch['channel'] != 'tg' or ch['ext_id'] != chat_id or (self.fixed_bot and ch['bot_id'] != self.fixed_bot):
                await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Riwayat tidak ditemukan")
                return
            if kind == "buka":
                db.open_chat(ch["id"])
                if not self.fixed_bot:
                    db.set_setting(f"tg_bot:{chat_id}", ch["bot_id"])
                await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Dilanjutkan")
                last = db.q("SELECT role, content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 2", (ch["id"],))
                recap = "\n".join(f"{'Anda' if r['role'] == 'user' else 'Bot'}: {r['content'][:200]}" for r in reversed(last))
                await self.send(chat_id, f"Melanjutkan **{ch['title'] or 'percakapan'}**.\n\n{recap}")
            else:
                await self.call("answerCallbackQuery", callback_query_id=cq["id"], text="Menyiapkan berkas…")
                name = re.sub(r"[^\w]+", "", (ch["title"] or "percakapan").lower())[:30] or "percakapan"
                await self.send_bytes(chat_id, db.export_chat(ch["id"]).encode(), f"{name}.md")

    # ---------- perintah ----------

    async def command(self, chat_id: str, text: str, m: dict | None = None) -> bool:
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        bot = self.bot_for_chat(chat_id)
        if cmd == "/batal":
            db.set_setting(f"tg_correction:{chat_id}", "")
            await self.send(chat_id, "Koreksi dibatalkan.")
            return True
        if cmd in ("/start", "/bantuan", "/help"):
            await self.send(chat_id, (
                f"Halo! Anda sedang bicara dengan **{bot['name']}**.\n\n"
                "Tulis saja permintaan Anda, misalnya:\n"
                "• cari harga emas hari ini\n• ingatkan saya rapat besok jam 9\n"
                "• buatkan bot yang tiap pagi merangkum berita teknologi\n\n"
                "**Perintah**\n"
                "/bot  daftar bot dan pindah bot\n/model  pilih model AI\n/baru  percakapan baru\n/riwayat  lanjutkan atau unduh percakapan lama\n"
                "/ingatan  isi ingatan\n"
                "/skill  skill yang sudah dipelajari\n/belajar  kandidat dan bukti pembelajaran\n/jadwal  jadwal aktif\n/laporan  laporan proyek (on/off)\n/status  kondisi server\n\n"
                "**Bot dengan akun Telegram sendiri**\n"
                "1. Buat bot baru di @BotFather, salin tokennya\n"
                "2. Kirim: /tokenbot namabot token\n"
                "3. Bot itu langsung aktif sebagai akun Telegram terpisah\n"
                "Lepas lagi dengan /lepastoken namabot\n\n"
                "Di bawah jawaban ada tombol Bagus dan Kurang tepat. Penilaian Anda dipakai agen untuk belajar."))
            return True
        if cmd == "/bot":
            akun = {t.fixed_bot: t.me.get("username") for t in _running.values() if t.fixed_bot}
            lines = []
            for b in db.bots(active_only=True):
                where = f"@{akun[b['id']]}" if akun.get(b["id"]) else "lewat bot ini"
                lines.append(f"• **{b['name']}** (nama: {b['id']}), {where}")
            if self.fixed_bot:
                await self.send(chat_id, f"Bot ini khusus **{bot['name']}**.\n\nSemua bot:\n" + "\n".join(lines))
                return True
            rows = [[{"text": f"{b['name']}" + (" (aktif)" if b["id"] == bot["id"] else ""),
                      "callback_data": f"bot:{b['id']}"}] for b in db.bots(active_only=True)]
            await self.send(chat_id, "**Semua bot**\n" + "\n".join(lines) + "\n\nPilih bot untuk diajak bicara di sini:", rows)
            return True
        if cmd == '/model':
            from . import harnesses
            if harnesses.external():
                chat=db.chat_for(bot['id'],'tg',str(chat_id));hid=db.setting('harness_mode')
                if harnesses.entry(hid).get('kind')=='acp':
                    await self.send(chat_id,'Antigravity ACP memakai model bawaan agy; tidak ada override per chat.')
                    return True
                if len(parts)>1:
                    try:
                        result=harnesses.select_chat_model(hid,chat,parts[1]);await self.send(chat_id,result['message'])
                    except ValueError as exc:await self.send(chat_id,str(exc))
                else:await self.send(chat_id,harnesses.entry(hid)['name']+' asli · model: '+(harnesses.chat_model(hid,chat) or 'belum diisi')+'\nGanti dengan /model ID_MODEL. API key/provider di Pengaturan → Harness.')
                return True
            from . import chat_models
            chat = db.chat_for(bot['id'], 'tg', chat_id)
            try:
                if len(parts) >= 2:
                    mode = '' if parts[1] in ('utama', 'default') else parts[1]
                    if len(parts) >= 3 or not mode:
                        result = await chat_models.select(chat, mode, parts[2] if len(parts) >= 3 else '')
                        await self.send(chat_id, result['message'])
                        return True
                    rows = await chat_models.choices(mode)
                    rows = [r for r in rows if r.get('fits', True)]
                    buttons = []
                    for row in rows[:20]:
                        # IDs can exceed Telegram's 64-byte callback limit; store a scoped index.
                        key = secrets.token_hex(8)
                        db.set_setting('tg_model_choice:' + key, json.dumps({'chat': chat['id'], 'backend': mode, 'model': row['id'], 'expires': time.time()+600}))
                        buttons.append([{'text': row.get('name', row['id'])[:60], 'callback_data': 'model:' + key}])
                    await self.send(chat_id, 'Pilih model. Model lokal berbagi satu mesin; pergantian dapat mengunduh bobot. Daftar kosong berarti hubungkan provider melalui web dahulu.', buttons or None)
                else:
                    active = chat_models.effective(bot, chat)
                    await self.send(chat_id, 'Model percakapan: ' + (active.get('backend') or db.setting('llm_backend')) + ' · ' + (active.get('model') or llm.default_model(active.get('backend'))) + '\n\nPilih layanan:', [[{'text': label, 'callback_data': 'models:' + mode}] for mode, label in [('utama','Ikuti model bot'),('auto','AI terhubung'),('local','Model lokal')]])
            except (ValueError, llm.LLMError) as exc: await self.send(chat_id, str(exc))
            return True
        if cmd == "/tokenbot":
            if m:  # token itu rahasia: hapus pesannya dari riwayat chat
                try:
                    await self.call("deleteMessage", chat_id=chat_id, message_id=m["message_id"])
                except Exception:
                    pass
            if len(parts) < 3:
                await self.send(chat_id, "Cara pakai: /tokenbot namabot token\nContoh: /tokenbot riset 123456:ABC…\nLihat nama bot dengan /bot.")
                return True
            target = find_bot(parts[1])
            if not target:
                await self.send(chat_id, f"Bot '{parts[1]}' tidak ada. Lihat daftar nama dengan /bot.")
                return True
            token = parts[2].strip()
            if token == db.setting("telegram_token"):
                await self.send(chat_id, "Itu token bot utama. Buat bot baru di @BotFather untuk token terpisah.")
                return True
            try:
                info = await _get_me(token)
            except Exception:
                await self.send(chat_id, 'Token ditolak atau Telegram tidak terjangkau.')
                return True
            db.save_bot({"id": target["id"], "telegram_token": token})
            await sync()
            await self.send(chat_id, f"Selesai. **{target['name']}** sekarang aktif sebagai @{info['username']}. "
                                     "Buka bot itu lalu kirim /start.")
            return True
        if cmd == "/lepastoken":
            target = find_bot(parts[1]) if len(parts) > 1 else None
            if not target:
                await self.send(chat_id, "Cara pakai: /lepastoken namabot")
                return True
            db.save_bot({"id": target["id"], "telegram_token": ""})
            await sync()
            await self.send(chat_id, f"**{target['name']}** tidak lagi punya akun Telegram sendiri. Tetap bisa dipakai lewat /bot di sini.")
            return True
        if cmd == "/baru":
            db.new_chat(bot["id"], "tg", chat_id)
            await self.send(chat_id, "Percakapan baru dimulai. Percakapan sebelumnya tersimpan di /riwayat.")
            return True
        if cmd == "/riwayat":
            rows = db.q("SELECT c.*, (SELECT COUNT(*) FROM messages m WHERE m.chat_id=c.id) n FROM chats c "
                        "WHERE (?='' OR bot_id=?) AND channel='tg' AND ext_id=? ORDER BY updated_at DESC LIMIT 20", (self.fixed_bot or '', self.fixed_bot or '', chat_id))
            rows = [r for r in rows if r["n"]]
            if not rows:
                await self.send(chat_id, "Belum ada riwayat percakapan.")
                return True
            lines, buttons = [], []
            for i, r in enumerate(rows, 1):
                when = time.strftime("%d/%m %H.%M", time.localtime(r["updated_at"] or 0))
                lines.append(f"{i}. {(db.bot(r['bot_id']) or {}).get('name', r['bot_id'])} · **{r['title'] or 'Percakapan'}** ({when}, {r['n']} pesan)" + ("  (sedang aktif)" if not r["archived"] else ""))
                row = [{"text": f"{i}. Unduh", "callback_data": f"unduh:{r['id']}"}]
                if r["archived"] or r['bot_id'] != bot['id']:
                    row.insert(0, {"text": f"{i}. Buka", "callback_data": f"buka:{r['id']}"})
                buttons.append(row)
            await self.send(chat_id, f"**Riwayat percakapan**\n" + "\n".join(lines), buttons)
            return True
        if cmd == "/ingatan":
            rows = db.q("SELECT * FROM memories ORDER BY id DESC LIMIT 20")
            await self.send(chat_id, "**Ingatan terbaru**\n" + ("\n".join(f"• {friendly(r['text'])}" for r in rows) or "(kosong)"))
            return True
        if cmd == '/belajar':
            from . import learning
            learning.init()
            rows = db.q("SELECT l.* FROM learning_candidates l JOIN messages m ON m.id=l.message_id JOIN chats c ON c.id=m.chat_id WHERE c.channel='tg' AND c.ext_id=? AND l.status='pending' ORDER BY l.id DESC LIMIT 5", (chat_id,))
            await self.send(chat_id, 'Pembelajaran: ' + (db.setting('self_improve') or 'review') + '. Prosedur tersimpan tidak mengubah bobot model.\n\n' + ('Pilih kandidat untuk mengaktifkan setelah meninjau bukti. Detail lengkap dan edit tersedia di web → Skill.' if rows else 'Belum ada kandidat dari percakapan Telegram ini.'))
            for row in rows:
                proof = '\n'.join(p['tool'] + ': ' + p['result'][:200] for p in json.loads(row['evidence']))
                await self.send(chat_id, row['name'] + '\n\n' + row['steps'] + '\n\nBukti:\n' + proof,
                                [[{'text':'Terima prosedur','callback_data':f"learn:{row['message_id']}"}]])
            return True
        if cmd == "/skill":
            rows = db.q("SELECT * FROM skills WHERE active=1 ORDER BY updated_at DESC LIMIT 15")
            await self.send(chat_id, "**Skill yang sudah dipelajari**\n" + (
                "\n".join(f"• **{r['name']}** ({r['wins']} bagus, {r['fails']} kurang): {friendly(r['when_to_use'])}" for r in rows) or "(belum ada)"))
            return True
        if cmd == "/jadwal":
            from .tools import Ctx, list_schedules
            chat = db.chat_for(bot["id"], "tg", chat_id)
            await self.send(chat_id, "**Jadwal**\n" + await list_schedules(Ctx(bot, chat, "tg", chat_id)))
            return True
        if cmd == '/laporan':
            from . import progress_reports
            if ' '.join(parts[1:]).strip().lower()=='off':
                db.set_setting('progress_reports_enabled','0')
                await self.send(chat_id,'Laporan otomatis dihentikan. /laporan on untuk mengaktifkan kembali.')
            else:
                db.set_setting('progress_report_chat',str(chat_id))
                db.set_setting('progress_reports_enabled','1')
                try:await progress_reports.emit(force=True)
                except Exception:await self.send(chat_id,'Laporan belum berhasil dikirim. Periksa koneksi Telegram dan status proyek.')
            return True
        if cmd == "/status":
            from .web import system_stats
            s = await system_stats()
            await self.send(chat_id, (
                f"RAM terpakai {s['ram_used_mb']} / {s['ram_total_mb']} MB (sisa {s['ram_available_mb']} MB)\n"
                f"CPU load: {s['load']}\nDisk sisa: {s['disk_free_gb']} GB\n"
                f"Model: {pretty(s['model'])}\nDi RAM: {', '.join(pretty(x.split(' (')[0]) for x in s['loaded']) or 'belum dimuat'}\n"
                f"Antrean: {s['queue']}"))
            return True
        return False


_running: dict[str, TgBot] = {}


async def _send_via(bot: dict, chat_id: str, text: str):
    token = bot.get("telegram_token") or db.setting("telegram_token")
    tg = _running.get(token)
    if tg:
        await tg.send(chat_id, text)


_sync_lock = asyncio.Lock()


async def sync():
    """Nyalakan/matikan poller sesuai token yang tersimpan. Dipanggil saat mulai dan setiap pengaturan berubah."""
    async with _sync_lock:
        await _sync_locked()


async def _sync_locked():
    hub.telegram_sender = _send_via
    mode = native_telegram.engine()
    wanted: dict[str, str | None] = {}
    main = db.setting("telegram_token")
    if main:
        wanted[main] = None
    for b in db.bots(active_only=True):
        if b.get("telegram_token") and b["telegram_token"] != main:
            wanted[b["telegram_token"]] = b["id"]
    for token, tg in list(_running.items()):
        if (token not in wanted or wanted[token] != tg.fixed_bot or (tg.task and tg.task.done())
                or (tg.transport is not None) != (mode == 'native')):
            await _stop(tg)
            _running.pop(token)
    for token, fixed in wanted.items():
        if token not in _running:
            tg = TgBot(token, fixed)
            if mode == "native":
                # One bounded worker per active token; omitted until a token exists.
                tg.transport = native_telegram.Transport(token)
                try:
                    await tg.transport.start()
                except Exception:
                    print('[telegram] mesin native tidak aktif. Periksa konfigurasi dan token bot.')
                    continue
            _running[token] = tg
            tg.task = asyncio.create_task(tg.poll())


async def _stop(tg: TgBot):
    """Hentikan satu poller dan worker native-nya (rekonfigurasi atau keluar)."""
    tg.stopped = True
    tasks = set(tg.handlers)
    if tg.task: tasks.add(tg.task)
    tasks.discard(asyncio.current_task())  # /lepastoken may stop its own account.
    for task in tasks: task.cancel()
    if tasks: await asyncio.gather(*tasks, return_exceptions=True)
    tg.task = None
    if tg.transport is not None:
        await tg.transport.close()


async def shutdown():
    """Reap every poller and native worker; called when the app stops."""
    async with _sync_lock:
        for tg in list(_running.values()):
            await _stop(tg)
        _running.clear()
        hub.telegram_sender = None


def status() -> list[dict]:
    return [{"username": t.me.get("username"), "bot": t.fixed_bot or "(utama)"} for t in _running.values()]

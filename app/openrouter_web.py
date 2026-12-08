"""Private, one-shot PKCE exchange; only the Rust helper talks to the token endpoint."""
import asyncio
import hashlib
import ipaddress
import json
import os
import re
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from aiohttp import web
from . import db, native_bins

routes = web.RouteTableDef()
BASE = 'https://openrouter.ai/api/v1'
LOGIN_TTL = 300
KEY_TTL = 3600  # Local ceiling, even if the user selects a longer provider expiration.
_lock = asyncio.Lock()


@dataclass(repr=False)
class Flow:
    owner: bytes
    id: str
    proc: asyncio.subprocess.Process
    deadline: float
    timer: asyncio.TimerHandle


@dataclass(repr=False)
class Grant:
    owner: bytes
    key: str
    expires: float
    timer: asyncio.TimerHandle


_pending: Flow | None = None
_grant: Grant | None = None


def forget():
    global _grant
    if _grant:
        _grant.timer.cancel()
        _grant = None


def connected():
    if _grant and _grant.expires <= time.monotonic():
        forget()
    return _grant is not None


def credentials():
    if not connected():
        raise ValueError('Sesi OpenRouter tidak aktif. Hubungkan ulang di Koneksi AI atau putuskan untuk memulihkan sumber lama.')
    return _grant.key


def model_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/~-]{0,199}', value) or '://' in value:
        raise ValueError('ID model OpenRouter tidak valid.')
    return value


def response(**fields):
    return web.json_response(fields, headers={'Cache-Control': 'no-store'})


def owner(request):
    from .web import COOKIE
    if request.method == 'POST' and (request.content_type != 'application/json' or
            (not request.headers.get('Origin') and request.headers.get('Sec-Fetch-Site') in ('cross-site', 'same-site'))):
        raise web.HTTPForbidden(text='Permintaan lintas situs ditolak.')
    try:
        local = ipaddress.ip_address(request.remote or '').is_loopback and urlsplit('//'+request.host).hostname in ('localhost','127.0.0.1','::1')
    except ValueError:
        local = False
    if not request.secure and not local:
        raise ValueError('Gunakan HTTPS atau buka dari loopback pada komputer ini.')
    return session_id(request.cookies[COOKIE])


def session_id(cookie):
    return hashlib.sha256(cookie.encode()).digest()


async def stop(proc):
    if proc.returncode is None:
        try: proc.kill()
        except ProcessLookupError: pass
    await proc.communicate()


async def drop_flow():
    global _pending
    if _pending:
        flow, _pending = _pending, None
        flow.timer.cancel()
        await stop(flow.proc)


async def expire(flow_id):
    async with _lock:
        if _pending and _pending.id == flow_id:
            await drop_flow()


async def close(_app=None, *, session=None):
    async with _lock:
        if _grant and session in (None, _grant.owner):
            forget()
        if _pending and session in (None, _pending.owner):
            await drop_flow()


@routes.get('/api/openrouter')
async def status(request):
    session = owner(request)
    live = connected()
    return response(connected=live, active=db.setting('llm_backend') == 'openrouter',
                    owned=live and _grant.owner == session,
                    model=db.setting('openrouter_model') or 'openrouter/free')


@routes.post('/api/openrouter/start')
async def begin(request):
    global _pending
    session = owner(request)
    async with _lock:
        if connected():
            raise ValueError('OpenRouter sudah terhubung. Putuskan dari sesi pemilik sebelum mengganti akun.')
        if _pending and _pending.owner != session:
            raise ValueError('Login sedang berlangsung di sesi lain. Tunggu paling lama lima menit.')
        await drop_flow()
        exe = native_bins.executable('agenmini-oauth')
        loop = asyncio.get_running_loop()
        end = loop.time() + LOGIN_TTL
        try:
            proc = await asyncio.create_subprocess_exec(exe, 'web-login', stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL, env={k:os.environ[k] for k in ('SYSTEMROOT','WINDIR') if k in os.environ}, limit=8192)
        except OSError:
            raise ValueError('Helper OpenRouter tidak dapat dijalankan. Periksa pemasangan native.') from None
        try:
            async with asyncio.timeout_at(min(end, loop.time() + 5)):
                link = await record(proc, 'url')
            if not link.startswith('https://openrouter.ai/auth?') or not re.fullmatch(r'[!-~]+', link):
                raise ValueError()
            flow_id = secrets.token_urlsafe(24)
            timer = loop.call_at(end, lambda: asyncio.create_task(expire(flow_id)))
            _pending = Flow(session, flow_id, proc, end, timer)
            return response(url=link, flow=flow_id)
        except (ValueError, TimeoutError, OSError, RecursionError):
            raise ValueError('Tidak dapat memulai login OpenRouter.') from None
        finally:
            if not _pending: await stop(proc)


async def record(proc, field):
    line = await proc.stdout.readline()
    if not line.endswith(b'\n'): raise ValueError()
    row = json.loads(line)
    if not isinstance(row, dict) or set(row) != {field} or not isinstance(row[field], str): raise ValueError()
    return row[field]


@routes.post('/api/openrouter/finish')
async def finish(request):
    global _grant
    from .web import COOKIE, check_token
    session=owner(request)
    try:
        data = await request.clone(client_max_size=8192).json()
    except (ValueError, RecursionError):
        raise ValueError('Data login tidak valid.') from None
    if (not isinstance(data, dict) or set(data) != {'flow','code','model'} or
            not isinstance(data['code'], str) or not re.fullmatch(r'[!-~]{1,4096}', data['code'])):
        raise ValueError('Isi kode persetujuan dari OpenRouter.')
    model = model_id(data.get('model'))
    async with _lock:
        if not _pending or _pending.owner != session or _pending.id != data.get('flow'):
            raise ValueError('Sesi login tidak cocok atau sudah berakhir. Mulai login lagi.')
        proc = _pending.proc
        try:
            end = min(_pending.deadline, asyncio.get_running_loop().time() + 95)
            if end <= asyncio.get_running_loop().time(): raise ValueError()
            async with asyncio.timeout_at(end):
                proc.stdin.write(json.dumps({'code':data['code']}, separators=(',', ':')).encode()+b'\n')
                await proc.stdin.drain()
                proc.stdin.close()
                key = await record(proc, 'key')
                if not re.fullmatch(r'[!-~]{1,4096}', key) or await proc.stdout.read(1) or await proc.wait(): raise ValueError()
        except (ValueError, TimeoutError, OSError, RecursionError):
            raise ValueError('Kode ditolak, kedaluwarsa, atau provider tidak terjangkau. Mulai login lagi.') from None
        finally:
            await drop_flow()
        cookie = request.cookies[COOKIE]
        if not check_token(cookie):
            raise ValueError('Sesi web berakhir. Masuk ulang sebelum menghubungkan OpenRouter.')
        ttl = min(KEY_TTL, int(cookie.split('.', 1)[0]) - time.time())
        if db.setting('llm_backend') != 'openrouter':
            db.set_setting('openrouter_previous_backend', db.setting('llm_backend'))
        db.set_setting('openrouter_model', model)
        db.set_setting('llm_backend', 'openrouter')
        _grant = Grant(session, key, time.monotonic() + ttl, asyncio.get_running_loop().call_later(ttl, forget))
        return response(connected=True)


@routes.post('/api/openrouter/disconnect')
async def disconnect(request):
    session = owner(request)
    async with _lock:
        if (connected() and _grant.owner != session) or (_pending and _pending.owner != session):
            raise ValueError('Putuskan koneksi dari sesi yang memulai login.')
        forget()
        await drop_flow()
        if db.setting('llm_backend') == 'openrouter':
            db.set_setting('llm_backend', db.setting('openrouter_previous_backend') or 'online')
    return response(connected=False)

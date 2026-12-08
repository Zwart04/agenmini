"""Tool-free team inference. Route before execution, never replay a failed turn."""
import asyncio
import ipaddress
import json
import os
from urllib.parse import urlsplit

from . import config, db, llm, office, router, runtime_status, usage_meter
from .native_bins import executable


class NativeChatError(ValueError):
    """Only locally generated, credential-free messages may reach the team room."""


def address(base):
    """Only endpoints represented exactly by the Rust SocketAddr + fixed path."""
    try:
        url = urlsplit(base)
        if (url.scheme != 'http' or url.username is not None or url.password is not None
                or url.path not in ('/v1', '/v1/') or any(c in base for c in '?#%\\\r\n\t')):
            return None
        ip = ipaddress.ip_address('127.0.0.1' if url.hostname == 'localhost' else url.hostname)
        port = 80 if url.port is None else url.port
        if not ip.is_loopback or not port:
            return None
        return f'[{ip}]:{port}' if ip.version == 6 else f'{ip}:{port}'
    except ValueError:
        return None


def route(model):
    mode = os.environ.get('AGENMINI_TEAM_CHAT_ENGINE', 'python')
    if mode == 'python':
        return None
    if mode not in ('native', 'loopback'):
        raise NativeChatError('AGENMINI_TEAM_CHAT_ENGINE harus python, loopback, atau native.')
    backend = llm.active_backend()
    # llm.chat treats this sentinel as an online override, even on other
    # backends. Do not reinterpret it as a local model or switch endpoints.
    if backend != 'online' and (model or llm.default_model(backend)) == 'online':
        if mode == 'native':
            raise NativeChatError('Pilih backend online langsung untuk endpoint model lokal.')
        return None
    if backend == 'local':
        base = os.environ.get('LOCAL_API_BASE', 'http://local:8080/v1')
        model = llm.default_model('local')  # managed server serves the selected GGUF
        key = ''
    elif backend in ('online', 'compatible'):
        base = db.setting(backend + '_base')
        key = db.setting(backend + '_key')
        model = model or llm.default_model(backend)
        if backend == 'online' and model == 'online':
            model = db.setting('online_model')
    else:
        base = ''
    socket = address(base)
    if socket and not router.managed_endpoint(base):
        return {'address': socket, 'model': model, 'api_key': key}
    if mode == 'native':
        raise NativeChatError('Chat native memerlukan endpoint model lokal HTTP loopback dengan path /v1.')
    return None


async def infer(target, context):
    try:
        program = executable('agenmini-chat')
    except ValueError as exc:
        raise NativeChatError('agenmini-chat tidak tersedia. Pasang binary native atau pilih mesin Python.') from exc
    backend, model = llm.active_backend(), target['model']
    if llm.gate.busy:
        office.phase('Menunggu giliran model…', 'queued')
    await llm.gate.acquire(llm.PRIO_TASK)
    busy_path = config.DATA_DIR / 'model-busy'
    try:
        llm.gate.current = model
        office.phase('Berpikir…', 'thinking')
        busy_path.parent.mkdir(parents=True, exist_ok=True)
        busy_path.write_text(model or 'AI')
        capacity = int(db.setting('num_ctx') or 8192)
        max_tokens = int(db.setting('max_tokens') or 900)
        if backend == 'local':
            if model != llm.default_model('local') or not (await runtime_status.state())['ready']:
                raise NativeChatError('Model lokal belum siap atau pilihan model berubah.')
            capacity = min(capacity, await runtime_status.context_window())
        request = json.dumps({**target, 'messages': context, 'capacity': capacity,
                              'max_tokens': max_tokens}, ensure_ascii=False).encode()
        if len(request) > 131072:
            raise NativeChatError('Konteks chat terlalu panjang.')
        # Absolute trusted executable. No host credentials or proxy environment
        # go to the model worker; Windows needs SystemRoot for system DLLs.
        env = {'SystemRoot': os.environ['SystemRoot']} if os.name == 'nt' else {}
        child = await asyncio.create_subprocess_exec(program, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env)
        stats = None
        try:
            raw, _ = await child.communicate(request)
            result = json.loads(raw) if raw else {}
            stats = result.get('stats')
            if child.returncode:
                raise NativeChatError('Chat native gagal. Periksa anggaran konteks, koneksi, dan jawaban teks model.')
            reply = result['content']
            if not reply.strip() or len(reply) > 6000 or result['tool_calls']:
                raise NativeChatError('Jawaban native kosong, terlalu panjang, atau meminta alat.')
            return result
        finally:
            if child.returncode is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
                await child.communicate()
            # No stats envelope means Rust rejected input before contacting
            # the server. A killed worker may have sent an unmetered request.
            if stats is not None or child.returncode != 1:
                usage_meter.record(backend, model, stats or {})
    finally:
        try:
            busy_path.unlink(missing_ok=True)
        finally:
            llm.gate.current = ''
            llm.gate.release()

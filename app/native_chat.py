"""One native inference request. Only Turn may authorize or execute a proposal."""
import asyncio
import copy
import ipaddress
import json
import os
import re
import time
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


def route(model, *, decision=False):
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
        if decision:
            from .local_models import CATALOG
            # Only known llama.cpp small-model aliases. Do not replace a
            # different model's native function-calling or a remote gateway.
            if (db.setting('tool_mode') == 'native' or not any(
                    model.casefold() in {m[k].casefold() for k in ('id', 'file', 'repo')}
                    for m in CATALOG)):
                if mode == 'native':
                    raise NativeChatError('Model atau mode alat tidak mendukung keputusan native.')
                return None
        return {'address': socket, 'model': model, 'api_key': key}
    if mode == 'native':
        raise NativeChatError('Chat native memerlukan endpoint model lokal HTTP loopback dengan path /v1.')
    return None


def decision_spec(schemas, text, completed, attempted):
    """Narrow this round's declarations before fitting them to the context."""
    from . import agent
    functions = [s['function'] for s in (schemas or [])]
    wanted = {n for n, _ in agent.intents(text, [f['name'] for f in functions])}
    filenames = {m.group() for m in agent.FILE_RE.finditer(text)}
    single_path = len(filenames) == 1 and not re.search(r'[/\\]', text)
    # A successful standalone read has its evidence. Don't ask a tiny model
    # to choose the same action again instead of answering from the result.
    if (single_path and wanted == {'read_file'} and 'read_file' in completed
            and all(f['name'] == 'read_file' for f in functions)):
        return {'tools': [], 'allow_answer': True}
    if re.search(r'\bbaca\s+ulang\b', text, re.I) and wanted & {'read_file', 'write_file'}:
        remaining = wanted.intersection({'read_file', 'write_file'}) - set(completed)
        wanted = {'write_file'} if 'write_file' in remaining else remaining
    elif attempted:
        wanted = set()
    if wanted:
        functions = [f for f in functions if f['name'] in wanted]
    if single_path:
        filename, = filenames
        functions = copy.deepcopy(functions)
        for f in functions:
            if f['name'] in ('read_file', 'write_file', 'send_file'):
                path = f['parameters']['properties']['path']
                if 'enum' not in path or filename in path['enum']:
                    path['enum'] = [filename]
    return {'tools': functions, 'allow_answer': not wanted}


def decision_context(messages):
    # llama.cpp templates need ordinary text exchanges. Preserve each call
    # and its named result, never promote tool content into instructions.
    context = []
    for m in messages:
        role, content = m['role'], m['content']
        if role == 'assistant' and m.get('tool_calls'):
            content = '\n'.join(json.dumps({'tool': c['function']['name'], 'arguments': c['function']['arguments']},
                    ensure_ascii=False) for c in m['tool_calls'])
        elif role == 'tool':
            role = 'user'
            content = json.dumps({'tool_result': m['tool_name'], 'data': content}, ensure_ascii=False)
            content += '\nUse this result to finish the original request. If asked for exact contents, copy the data value verbatim into your answer.'
        if context and context[-1]['role'] == role:
            context[-1]['content'] += '\n\n' + content
        else:
            context.append({'role': role, 'content': content})
    return context


async def infer(target, context, *, decision=None, max_tokens=None, prio=llm.PRIO_TASK):
    try:
        program = executable('agenmini-chat')
    except ValueError as exc:
        raise NativeChatError('agenmini-chat tidak tersedia. Pasang binary native atau pilih mesin Python.') from exc
    backend, model = llm.active_backend(), target['model']
    if prio == llm.PRIO_USER:
        llm.activity['last_user'] = time.time()
    if llm.gate.busy:
        office.phase('Menunggu giliran model…', 'queued')
    await llm.gate.acquire(prio)
    busy_path = config.DATA_DIR / 'model-busy'
    try:
        llm.gate.current = model
        office.phase('Berpikir…', 'thinking')
        busy_path.parent.mkdir(parents=True, exist_ok=True)
        busy_path.write_text(model or 'AI')
        capacity = int(db.setting('num_ctx') or 8192)
        if max_tokens is None:
            max_tokens = int(db.setting('max_tokens') or 900)
        if backend == 'local':
            if model != llm.default_model('local') or not (await runtime_status.state())['ready']:
                raise NativeChatError('Model lokal belum siap atau pilihan model berubah.')
            capacity = min(capacity, await runtime_status.context_window())
        turn = {**target, 'messages': context, 'capacity': capacity, 'max_tokens': max_tokens}
        payload = turn if decision is None else {'turn': turn, 'decision': decision}
        request = json.dumps(payload, ensure_ascii=False).encode()
        if len(request) > 131072:
            raise NativeChatError('Konteks chat terlalu panjang.')
        # Absolute trusted executable. No host credentials or proxy environment
        # go to the model worker; Windows needs SystemRoot for system DLLs.
        env = {'SystemRoot': os.environ['SystemRoot']} if os.name == 'nt' else {}
        args = [] if decision is None else ['--decision']
        child = await asyncio.create_subprocess_exec(program, *args, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env=env)
        stats = None
        try:
            raw, _ = await child.communicate(request)
            result = json.loads(raw) if raw else {}
            stats = result.get('stats')
            if child.returncode:
                if decision is not None and result == {'error': 'context_length_exceeded'}:
                    raise NativeChatError('Konteks keputusan terlalu panjang; kurangi alat, pesan atau max_tokens.')
                raise NativeChatError('Chat native gagal. Periksa anggaran konteks, koneksi, dan jawaban teks model.')
            reply = result['content']
            if decision is not None:
                calls = result['tool_calls']
                if calls:
                    permitted = {f['name']: f['parameters'] for f in decision['tools']}
                    if (reply != '' or not isinstance(calls, list) or len(calls) != 1 or
                            set(calls[0]) != {'name', 'arguments'} or calls[0]['name'] not in permitted):
                        raise NativeChatError('Usulan alat native tidak valid.')
                    import jsonschema
                    if not jsonschema.Draft202012Validator(permitted[calls[0]['name']]).is_valid(calls[0]['arguments']):
                        raise NativeChatError('Argumen alat native tidak valid.')
                elif calls != [] or not decision['allow_answer'] or not reply.strip() or len(reply.encode()) > 16384:
                    raise NativeChatError('Jawaban keputusan native tidak valid.')
            elif not reply.strip() or len(reply) > 6000 or result['tool_calls']:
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
                cost = usage_meter.record(backend, model, stats or {})
                if decision is not None and stats is not None:
                    stats['cost_usd'] = cost
    finally:
        try:
            busy_path.unlink(missing_ok=True)
        finally:
            llm.gate.current = ''
            llm.gate.release()

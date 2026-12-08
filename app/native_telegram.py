"""Native Telegram Bot API transport (Rust worker).

The worker owns HTTPS transport, byte/time bounds, and retry policy; Python keeps
authorization, pairing, commands, and the shared agent turn. The bot token never
appears in argv or logs: it travels only over the private stdin handshake, and a
mutation is attempted once so an ambiguous failure cannot duplicate a send.
"""
import asyncio
import base64
import json
import os

from .native_bins import executable

ENGINE = 'AGENMINI_TELEGRAM_ENGINE'
# A 20 MB payload is ~27 MB once base64-encoded; the reader must not truncate it.
_STREAM_LIMIT = 40 * 1024 * 1024
MAX_MEDIA = 20 * 1024 * 1024


class TelegramError(RuntimeError):
    """A refused or unreachable Bot API call. Never carries the token.

    The transport flag is True when no answer arrived, so a host must not
    replay a mutation: an ambiguous send could otherwise be delivered twice.
    """

    def __init__(self, message: str, transport: bool = False):
        super().__init__(message)
        self.transport = transport


def engine() -> str:
    mode = os.environ.get(ENGINE, 'python')
    if mode not in ('python', 'native'):
        raise TelegramError('AGENMINI_TELEGRAM_ENGINE harus python atau native.')
    return mode


def _timeout(method: str) -> float:
    if method == 'getUpdates':
        return 80.0
    if method == 'upload':
        return 240.0
    if method == 'download':
        return 90.0
    return 80.0


class Transport:
    """One bounded Rust worker per active bot token."""

    def __init__(self, token: str):
        self.token = token
        self.proc = None
        self._pending: dict[int, asyncio.Future] = {}
        self._next = 1
        self._write = asyncio.Lock()
        self._reader = None
        self._closed = False

    async def start(self):
        try:
            program = executable('agenmini-telegram')
        except ValueError as exc:
            raise TelegramError(
                'agenmini-telegram tidak tersedia. Pasang binary native atau pilih mesin Python.') from exc
        env = {'SystemRoot': os.environ['SystemRoot']} if os.name == 'nt' else {}
        self.proc = await asyncio.create_subprocess_exec(
            program, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, env=env, limit=_STREAM_LIMIT)
        try:
            async with asyncio.timeout(20):
                await self._send({'token': self.token})
                message = self._parse(await self.proc.stdout.readline())
                if not message or message.get('ready') is not True:
                    raise TelegramError('Mesin Telegram native menolak token.')
            self._reader = asyncio.create_task(self._read_loop(self.proc.stdout))
        finally:
            if self._reader is None:
                await self.close()

    async def call(self, method: str, params: dict | None = None):
        if self._closed or self.proc is None or self.proc.returncode is not None:
            raise TelegramError('Mesin Telegram native tidak aktif.', True)
        if len(self._pending) >= 12:
            raise TelegramError('Mesin Telegram native sibuk.', True)
        loop = asyncio.get_running_loop()
        request_id = self._next
        self._next += 1
        future = loop.create_future()
        self._pending[request_id] = future
        try:
            async with asyncio.timeout(_timeout(method)):
                await self._send({'id': request_id, 'method': method, 'params': params or {}})
                message = await future
        except (TimeoutError, BrokenPipeError, ConnectionResetError) as exc:
            raise TelegramError('Telegram tidak menjawab.', True) from exc
        finally:
            self._pending.pop(request_id, None)
            if not future.done(): future.cancel()
        if message.get('ok') is True:
            return message.get('result')
        raise TelegramError(message.get('description') or 'Telegram gagal.', bool(message.get('transport')))

    async def download(self, file_id: str) -> bytes:
        result = await self.call('download', {'file_id': file_id})
        data = result.get('data') if isinstance(result, dict) else None
        if not isinstance(data, str):
            raise TelegramError('Unduhan Telegram tidak valid.')
        try:
            return base64.b64decode(data, validate=True)
        except ValueError as exc:
            raise TelegramError('Unduhan Telegram rusak.') from exc

    async def upload(self, chat_id, data: bytes, filename: str, kind: str,
                     caption: str = '', parse_mode: str = ''):
        if len(data) > MAX_MEDIA:
            raise TelegramError('Berkas Telegram melebihi 20 MiB.')
        payload = {'kind': kind, 'chat_id': str(chat_id), 'filename': filename,
                   'data': base64.b64encode(data).decode(), 'caption': caption}
        if parse_mode:
            payload['parse_mode'] = parse_mode
        return await self.call('upload', payload)

    async def close(self):
        self._closed = True
        proc, self.proc = self.proc, None
        if proc is not None:
            if proc.returncode is None:
                try: proc.kill()
                except ProcessLookupError: pass
            # Let the reader drain stdout: waiting on a full pipe can deadlock.
            if self._reader is None: await proc.communicate()
            else: await proc.wait()
        if self._reader is not None:
            await self._reader
            self._reader = None

    async def _send(self, payload: dict):
        line = (json.dumps(payload, ensure_ascii=False, separators=(',', ':')) + '\n').encode()
        async with self._write:
            if self.proc is None or self.proc.stdin is None:
                raise TelegramError('Mesin Telegram native tidak aktif.')
            self.proc.stdin.write(line)
            try:
                await self.proc.stdin.drain()
            except (ConnectionResetError, BrokenPipeError) as exc:
                raise TelegramError('Mesin Telegram native terputus.', True) from exc

    async def _read_loop(self, stdout):
        try:
            while True:
                line = await stdout.readline()
                if not line:
                    break
                message = self._parse(line)
                if not message:
                    continue
                future = self._pending.pop(message.get('id'), None)
                if future is not None and not future.done():
                    future.set_result(message)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        finally:
            error = TelegramError('Mesin Telegram native berhenti.', True)
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(error)
            self._pending.clear()
            self._closed = True

    @staticmethod
    def _parse(line) -> dict | None:
        try:
            value = json.loads(line)
        except (ValueError, TypeError):
            return None
        return value if isinstance(value, dict) else None


async def get_me(token: str) -> dict:
    """getMe through a throwaway worker; only the native engine uses this."""
    transport = Transport(token)
    await transport.start()
    try:
        info = await transport.call('getMe', {})
    finally:
        await transport.close()
    if not isinstance(info, dict) or not info.get('username'):
        raise TelegramError('token ditolak')
    return info
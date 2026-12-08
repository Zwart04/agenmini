"""Admin-installed ACP only. Capability denial is not an OS filesystem/network sandbox."""
import os
import tempfile
from pathlib import Path

from . import config


ROW = dict(id='agy', name='Antigravity · ACP', kind='acp', version='ACP v1', keys=[],
           source='https://antigravity.google/docs/ide/extensions/acp/',
           description='Chat teks melalui CLI agy resmi. Biner, profil privat dan login disiapkan admin. '
                       'Permintaan izin ditolak; alat internal CLI tetap tunduk pada izin OS.')
SETUP = 'Admin harus menyiapkan AGEN_ACP_BIN, AGEN_AGY_BIN dan AGEN_AGY_HOME (path absolut untuk pekerja).'


def _paths():
    paths = [Path(os.environ.get(k, '')) for k in ('AGEN_ACP_BIN', 'AGEN_AGY_BIN', 'AGEN_AGY_HOME')]
    if not all(p.is_absolute() for p in paths):
        raise ValueError(SETUP)
    # Resolve links before use, including those into writable workspaces/runtime caches.
    blocked = (config.WORK_DIR.resolve(), Path(os.environ.get('AGEN_HARNESS_DIR', config.DATA_DIR / 'harness-runtime')).resolve())
    try:
        resolved = [p.resolve(strict=True) for p in paths]
    except (RuntimeError, OSError):
        raise ValueError(SETUP) from None
    if any(p.is_relative_to(root) for p in (*paths, *resolved) for root in blocked):
        raise ValueError(SETUP)
    bridge, agent, home = resolved
    if any(p.is_relative_to(home) for p in (bridge, agent)):
        raise ValueError(SETUP)
    if not all(p.is_file() and os.access(p, os.X_OK) and (os.name != 'nt' or p.suffix.lower() == '.exe')
               for p in (bridge, agent)) or not home.is_dir():
        raise ValueError(SETUP)
    return bridge, agent, home


def require_ready():
    try:
        _paths()
    except OSError:
        raise ValueError(SETUP) from None


def status():
    try:
        _paths()
    except (ValueError, OSError):
        return {'phase': 'absent', 'message': SETUP}
    return {'phase': 'installed', 'message': 'Executable dan profil tersedia. Versi ACP, login dan kuota belum diuji.'}


async def run(prompt, on_event, process):
    bridge, agent, home = _paths()
    env = {k: str(v) for k, v in [('AGEN_AGY_BIN', agent), ('AGEN_AGY_HOME', home)]}
    key = os.environ.get('AGEN_AGY_API_KEY', '')
    if key:
        env['AGEN_AGY_API_KEY'] = key
    if os.name == 'nt':
        env.update({k: os.environ[k] for k in ('SYSTEMROOT', 'TEMP', 'TMP') if k in os.environ})
    await on_event('status', 'Menjalankan agy melalui ACP…')
    # Fresh cwd for this turn, no project files, no returned artifacts. CLI profile is persistent.
    with tempfile.TemporaryDirectory(prefix='agenmini-acp-') as work:
        if os.name != 'nt' and os.geteuid() == 0:
            os.chown(work, config.KERJA_UID, config.KERJA_GID)
        busy = config.DATA_DIR / 'harness-run-busy'
        busy.write_text('agy')
        try:
            code, text, _ = await process([str(bridge)], work, env, timeout=130, input_data=prompt.encode('utf-8'))
        except TimeoutError:
            raise ValueError('Waktu tunggu ACP habis.') from None
        finally:
            busy.unlink(missing_ok=True)
    if code == 2:
        raise ValueError('Autentikasi agy gagal. Jalankan agy acp --login sebagai pekerja atau siapkan API key admin.')
    if code or not text.strip():
        raise ValueError('Tidak ada jawaban ACP lengkap. Periksa versi agy, sandbox, profil, kuota dan batas proses.')
    return {'text': text.replace(key, '*') if key else text, 'tools': [], 'files': []}

"""Resolve shipped executables, never a command supplied by a chat or HTTP request."""
import os
from pathlib import Path

from . import config

_NAMES = {'agenmini-oauth': 'AGEN_OAUTH_BIN', 'agenmini-chat': 'AGEN_CHAT_BIN',
          'agenmini-acp': 'AGEN_ACP_BIN', 'agenmini-telegram': 'AGEN_TELEGRAM_BIN'}


def executable(name):
    if name not in _NAMES:
        raise ValueError('Program native tidak dikenal.')
    variable = _NAMES[name]
    override = os.environ.get(variable)
    filename = name + ('.exe' if os.name == 'nt' else '')
    server = Path(__file__).resolve().parent.parent
    candidates = [Path(override)] if override else []
    if not override:
        if server.name == 'server':
            candidates.append(server.parent / 'bin' / filename)
        if os.name == 'posix':
            candidates.append(Path('/usr/local/libexec/agenmini') / filename)
    for path in candidates:
        if not path.is_absolute():
            break
        try:
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if any(resolved.is_relative_to(root.resolve()) for root in (config.WORK_DIR, config.DATA_DIR)):
            continue
        if os.name == 'nt' and resolved.suffix.lower() != '.exe':
            continue
        if resolved.is_file() and os.access(resolved, os.X_OK):
            return str(resolved)
    raise ValueError(f'{name} tidak tersedia. Pasang paket native atau atur {variable} ke path absolut tepercaya di luar data dan ruang kerja.')

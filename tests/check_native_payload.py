"""Run with the installed interpreter and server cwd; never resolve via the checkout."""
import os
from pathlib import Path
import subprocess
import sys


def main():
    sys.path.insert(0, str(Path.cwd()))
    from app.native_bins import executable

    directory = Path(sys.argv[1]).resolve(strict=True)
    probes = [('agenmini-oauth', ['--help'], 0, 'agenmini-oauth'),
              ('agenmini-chat', ['--help'], 0, 'agenmini-chat'),
              ('agenmini-telegram', ['--help'], 0, 'agenmini-telegram'),
              ('agenmini-acp', [], 1, 'AGEN_AGY_BIN')]
    for name, args, status, marker in probes:
        path = Path(executable(name))
        expected = directory / (name + ('.exe' if os.name == 'nt' else ''))
        assert path == expected, (path, expected)
        env = os.environ.copy()
        env.pop('AGEN_AGY_BIN', None)
        proc = subprocess.run([path, *args], env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
        assert proc.returncode == status and marker.encode() in proc.stdout, (name, proc)
        print('PASS:', path)


if __name__ == '__main__':
    main()

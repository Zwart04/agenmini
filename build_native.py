"""Stage only host executables built from the locked workspace, never a Cargo tree."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
NAMES = ('agenmini-oauth', 'agenmini-acp', 'agenmini-chat', 'agenmini-telegram')


def stage(destination):
    target = ROOT / 'target'
    binaries = [arg for name in NAMES for arg in ('--bin', name)]
    subprocess.run(['cargo', 'build', '--release', '--locked', '--workspace', *binaries,
                    '--target-dir', target], cwd=ROOT, check=True)
    destination.mkdir(parents=True, exist_ok=True)
    for name in NAMES:
        filename = name + ('.exe' if os.name == 'nt' else '')
        path = destination / filename
        shutil.copy2(target / 'release' / filename, path)
        path.chmod(0o755)


if __name__ == '__main__':
    stage(Path(sys.argv[1]))

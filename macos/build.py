"""Apple Silicon portable. Build on the target host; ship no toolchains."""
import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import VERSION
from build_native import stage
from linux.build import archive_tree, copy_source


def build():
    if (sys.platform, platform.machine()) != ('darwin', 'arm64'):
        raise SystemExit('Build this archive on an Apple Silicon Mac.')
    dist = ROOT / 'dist'
    dist.mkdir(exist_ok=True)
    name = f'agenmini-{VERSION}-macos-arm64'
    dest = dist / (name + '.tar.gz')
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        payload = work / 'archive' / name
        payload.mkdir(parents=True)
        managed = work / 'managed'
        # uv verifies its managed Python download against its built-in checksum.
        subprocess.run(['uv', 'python', 'install', '--install-dir', managed, '--no-bin',
                        '--no-registry', '3.12'], check=True)
        interpreter, = (p for p in managed.glob('cpython-3.12.*') if p.is_dir() and not p.is_symlink())
        shutil.copytree(interpreter, payload / 'runtime', symlinks=True)
        subprocess.run(['uv', 'pip', 'install', '--python', payload/'runtime/bin/python3',
                        '--break-system-packages', '--only-binary=:all:', '-r', ROOT/'requirements.lock'], check=True)
        for directory in ('app', 'frontend'):
            copy_source(ROOT / directory, payload / 'server' / directory)
        for filename in ('LICENSE', 'THIRD_PARTY_NOTICES.md', 'requirements.lock', 'README.md'):
            shutil.copy2(ROOT / filename, payload)
        copy_source(ROOT / 'docs', payload / 'docs')
        shutil.copy2(ROOT/'linux/launcher.py', payload)
        command = payload / 'agenmini'
        shutil.copy2(ROOT/'macos/agenmini', command)
        command.chmod(0o755)
        stage(payload / 'bin')
        subprocess.run(['go', 'build', '-mod=readonly', '-trimpath', '-ldflags=-s -w', '-o',
                        payload/'bin/agenmini-gateway', './cmd/agenmini-gateway'],
                       cwd=ROOT/'gateway', env={**os.environ, 'CGO_ENABLED': '0'}, check=True)
        shutil.copy2(ROOT/'gateway/LICENSE', payload/'bin/GATEWAY-LICENSE')
        archive_tree(payload.parent, dest)
    with dest.open('rb') as f:
        checksum = hashlib.file_digest(f, 'sha256').hexdigest()
    dist.joinpath(dest.name+'.sha256').write_text(f'{checksum}  {dest.name}\n')


if __name__ == '__main__':
    build()

"""Exercise the source or relocated portable installation, using disposable user data."""
import http.cookiejar
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

PROBE = Path(__file__).resolve().parents[1]/'tests/check_native_payload.py'


def port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return str(sock.getsockname()[1])


def check(root, portable):
    server = root/'server' if portable else root
    py = root/'runtime/bin/python3' if portable else Path(sys.executable)
    directory = root/'bin' if portable else root/'target/release'
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp)/'data'
        web, gateway = port(), port()
        while web == gateway:
            gateway = port()
        url = 'http://127.0.0.1:' + web
        password = secrets.token_urlsafe(24)
        # No inherited provider keys, binary overrides or CI tokens.
        env = {'PATH': os.environ['PATH'], 'AGEN_HOST_HOME': tmp, 'HOME': tmp, 'DATA_DIR': str(data),
               'AGENMINI_DATA_DIR': str(data), 'WEB_HOST': '127.0.0.1', 'WEB_PORT_INTERNAL': web,
               'AGENMINI_PORT': web, 'AGENMINI_GATEWAY_PORT': gateway, 'WEB_PASSWORD': password,
               'WEB_TLS': '0', 'LLM_BACKEND': 'online'}
        if not portable:
            for kind in ('acp', 'oauth', 'chat', 'telegram'):
                env['AGEN_' + kind.upper() + '_BIN'] = str(directory/('agenmini-' + kind))
        subprocess.run([py, PROBE, directory], cwd=server, env=env, check=True)
        command = [root/'agenmini'] if portable else [py, '-m', 'app.main']
        proc = subprocess.Popen(command, cwd=server, env=env)
        try:
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError('Application exited before startup')
                try:
                    with urllib.request.urlopen(url+'/sehat', timeout=1) as response:
                        if json.load(response)['ok']:
                            break
                except OSError:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError('Startup timed out')
            if portable:
                password = (data/'initial-password.txt').read_text().strip()
                assert (data/'initial-password.txt').stat().st_mode & 0o777 == 0o600
                with urllib.request.urlopen('http://127.0.0.1:'+gateway+'/health', timeout=5) as response:
                    assert response.status == 200
            # The portable launcher opens the web UI, not a Finder .app bundle.
            with urllib.request.urlopen(url+'/manifest.json', timeout=5) as response:
                icons = json.load(response)['icons']
            assert {icon['sizes'] for icon in icons} >= {'192x192', '512x512'}
            for icon in icons:
                with urllib.request.urlopen(url+icon['src'], timeout=5) as response:
                    assert response.headers.get_content_type() == icon['type']
            client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            req = urllib.request.Request(url+'/api/login', data=json.dumps({'password': password}).encode(),
                                         headers={'Content-Type':'application/json', 'Origin':url})
            with client.open(req, timeout=10) as response:
                assert json.load(response)['ok']
            with client.open(url+'/api/groups/team/messages', timeout=5) as response:
                assert json.load(response)['members']
            with client.open(url, timeout=5) as response:
                assert b'/static/app.js' in response.read()
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=30)
        assert (data/'db/agen.sqlite').is_file()


if __name__ == '__main__':
    check(Path(sys.argv[2]).resolve(), sys.argv[1] == 'portable')

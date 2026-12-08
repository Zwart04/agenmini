"""Release smoke on CPU. Uses supplied checksum-verified llama.cpp b12144 and Qwen3.5 0.8B files; no accounts."""
import argparse
import asyncio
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def check():
    from app import agent, db, llm, main
    main.bootstrap(profile='blank')
    for key, value in {'harness_mode':'none', 'self_improve':'off', 'llm_backend':'local',
                       'local_model_id':'qwen35-08b', 'max_tokens':'80', 'num_ctx':'2048'}.items():
        db.set_setting(key, value)
    db.save_bot({'id':'text-smoke', 'name':'Reader', 'tools':[]})
    try:
        for channel in ('web','tg'):
            nonce = secrets.token_hex(4)
            turn = agent.Turn(db.bot('text-smoke'), channel, 'smoke')
            db.add_message(turn.chat['id'], 'user', 'old history ' * 400)
            db.add_message(turn.chat['id'], 'assistant', 'old response')
            started = time.monotonic()
            reply = await asyncio.wait_for(turn.run('Reply with only this code, unchanged: ' + nonce), 120)
            meta = reply['meta']
            assert (meta['status'],meta['mode'],meta['tools']) == ('done','native_text',[]), meta
            assert reply['text'].strip() == nonce, (channel, reply['text'])
            assert meta['stats']['dropped_turns'] == 1 and meta['stats']['usage_reported'], meta['stats']
            print(json.dumps({'channel':channel, 'exact_reply':True, 'seconds':round(time.monotonic()-started,2), **meta['stats']}), flush=True)
    finally:
        if llm._session: await llm._session.close()
        db.conn().close(); db._conn = None  # Windows cannot remove an open SQLite file.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('server','model','chat'): parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    server, model, chat = (p.resolve(strict=True) for p in (args.server,args.model,args.chat))
    with tempfile.TemporaryDirectory(prefix='agenmini-cpu-') as work:
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0)); port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        for name in ('GITHUB_TOKEN','GH_TOKEN','GH_CONFIG_DIR','XDG_CONFIG_HOME','CLOUDFLARE_API_TOKEN','CF_API_TOKEN'):
            os.environ.pop(name,None)
        os.environ.update(DATA_DIR=work, AGEN_HOST_HOME=work, GH_CONFIG_DIR=str(Path(work)/'empty-gh'),
                          TELEGRAM_TOKEN='', WEB_PASSWORD=secrets.token_urlsafe(24), AGEN_CHAT_BIN=str(chat),
                          LOCAL_API_BASE=url+'/v1', AGENMINI_TEAM_CHAT_ENGINE='native')
        with open(Path(work)/'llama.log','wb') as log:
            proc = subprocess.Popen([str(server),'-m',str(model),'--host','127.0.0.1','--port',str(port),
                                     '--alias','qwen35-08b','--parallel','1','-ngl','0','-t','3','-c','2048',
                                     '--jinja','--reasoning','off'],cwd=work,stdout=log,stderr=log)
            try:
                for _ in range(240):
                    if proc.poll() is not None: raise RuntimeError('llama-server exited before readiness')
                    try:
                        with urllib.request.urlopen(url+'/health',timeout=1) as response:
                            if response.status == 200: break
                    except OSError: time.sleep(.25)
                else: raise TimeoutError('llama-server readiness timeout')
                asyncio.run(check())
            finally:
                proc.terminate()
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired: proc.kill(); proc.wait()


if __name__ == '__main__': main()

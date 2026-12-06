"""Windows loopback-only test services; state and credentials stay outside Git."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import psutil

REPO = Path(__file__).resolve().parents[2]
AI = Path('C:/AI')
STATE = Path(os.environ['LOCALAPPDATA']) / 'PrivateAI' / 'obsidian-local-4060'
STATE.mkdir(parents=True, exist_ok=True)
ENGINE = AI / 'llama.cpp/b12921/llama-server.exe'
MODELS = {
    'Qwen4': ('qwen4/Qwen4-35B-A3B-Uncensored-AD-IQ3_S.gguf', 'qwen4/mmproj-Qwen4-35B-A3B-F16.gguf'),
    '9B': ('Qwen3.5-9B-Heretic-Q4_K_M.gguf','Qwen3.5-9B-Heretic-mmproj-F16.gguf'),
    '4B': ('Qwen3.5-4B-heretic-Q5_K_M.gguf','mmproj-Qwen3.5-4B-heretic-Q8_0.gguf'),
}
PORTS = {'model': 8080, 'api': 8000}


@contextmanager
def lifecycle_lock():
    import msvcrt
    with (STATE/'services.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def owned(name):
    file = STATE / (name+'.json')
    if not file.exists(): return None
    info = json.loads(file.read_text())
    try:
        proc = psutil.Process(info['pid'])
        if proc.create_time() == info['created'] and os.path.normcase(proc.exe()) == os.path.normcase(info['exe']):
            return proc, info
    except psutil.NoSuchProcess:
        pass
    return None


def shutdown(name):
    record = owned(name)
    if record:
        parent = record[0]
        children = parent.children(recursive=True)
        for child in reversed(children):
            try: child.terminate()
            except psutil.NoSuchProcess: pass
        try: parent.terminate()
        except psutil.NoSuchProcess: pass
        _, alive = psutil.wait_procs([*children,parent],timeout=8)
        if alive: raise RuntimeError(f'{name}: process has not stopped')
    (STATE/(name+'.json')).unlink(missing_ok=True)


def ready(client, name):
    path = '/ready' if name=='api' else '/health'
    try:
        data = client.get(f'http://127.0.0.1:{PORTS[name]}{path}',timeout=3).raise_for_status().json()
        return data.get('inference')=='llama.cpp' and data.get('ready') if name=='api' else data.get('status')=='ok'
    except (httpx.HTTPError, ValueError): return False


def start(client, name, args):
    record = owned(name)
    model = owned('model')
    if name=='api' and (not model or not ready(client,'model')): raise RuntimeError('Start the managed model first')
    settings = ({'model':args.model,'profile':args.profile,'context':args.context,'layers':args.layers,'vision':not args.text_only}
                if name=='model' else model[1]['settings'])
    if record:
        if record[1]['settings']!=settings or not ready(client,name): raise RuntimeError(f'{name}: stop the existing test before changing configuration')
        print(f'{name}: already ready'); return
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        sock.bind(('127.0.0.1',PORTS[name]))
    env = {k:v for k,v in os.environ.items() if not k.startswith(('PRIVATEAI_', 'LLAMA_ARG_'))}
    if name=='model':
        subprocess.run(['nvidia-smi','--query-gpu=name,memory.free','--format=csv,noheader'],check=True)
        weights, projector = [AI/'models'/file for file in MODELS[args.model]]
        engine = AI / 'llama.cpp/b13028/llama-server.exe' if args.model == 'Qwen4' else ENGINE
        for file in [engine,weights]+([projector] if settings['vision'] else []):
            if not file.is_file(): raise FileNotFoundError(file)
        cmd = [str(engine),'-m',str(weights),'--host','127.0.0.1','--port','8080','--alias','chat','-np','1','-c',str(args.context),
               '-ngl',str(args.layers),'--jinja','-fa','on','-ctk','q8_0','-ctv','q8_0','-b','256','-ub','128',
               '--reasoning', 'off' if args.profile=='Fast' else 'on', '--no-warmup','--cors-origins','localhost','--no-ui-mcp-proxy','--cache-ram','512','-lv','4']
        if args.model == 'Qwen4':
            cmd[cmd.index('--reasoning') + 1] = 'auto'
            cmd += ['--chat-template-kwargs', json.dumps({'enable_thinking': args.profile != 'Fast'})]
            cmd += ['--n-cpu-moe', '33', '--ctx-checkpoints', '2', '--load-mode', 'mmap', '--lazy-mode', 'on']
        if args.profile=='Reasoning' and args.model != 'Qwen4': cmd += ['--reasoning-budget','48']
        if settings['vision']: cmd += ['--mmproj',str(projector),'--no-mmproj-offload']
    else:
        env.update(PRIVATEAI_INFERENCE='llama.cpp',PRIVATEAI_ENV='development',PRIVATEAI_ENGINE_URL='http://127.0.0.1:8080',
                   PRIVATEAI_MODEL_ID=Path(MODELS[settings['model']][0]).stem,
                   PRIVATEAI_CONTEXT=str(settings['context']),PRIVATEAI_MODEL='chat',PRIVATEAI_DB=str(STATE/'test.sqlite3'),PRIVATEAI_VISION=str(int(settings['vision'])))
        if settings['model'] == 'Qwen4':
            prompts = {}
            for effort in ('off', 'low', 'high', 'xhigh'):
                response = client.post('http://127.0.0.1:8080/apply-template', json={
                    'messages': [{'role': 'user', 'content': 'One plus one?'}],
                    'chat_template_kwargs': {'reasoning_effort': effort, 'enable_thinking': effort != 'off'},
                })
                if response.is_success and isinstance(response.json().get('prompt'), str):
                    prompts[effort] = response.json()['prompt']
            if len(set(prompts.values())) == 4:
                env['PRIVATEAI_QWEN4_REASONING'] = '1'
        cmd = [sys.executable,'-m','uvicorn','server.app:app','--host','127.0.0.1','--port','8000','--workers','1','--no-access-log','--no-proxy-headers']
    logs = AI/'logs'; logs.mkdir(exist_ok=True)
    log = logs/f'{name}-{time.time_ns()}.log'
    with log.open('wb') as stream:
        child = subprocess.Popen(cmd,cwd=REPO,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
                                 creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        proc = psutil.Process(child.pid)
        info = dict(pid=proc.pid,created=proc.create_time(),exe=proc.exe(),settings=settings,log=str(log))
        tmp = STATE/(name+'.tmp'); tmp.write_text(json.dumps(info)); tmp.replace(STATE/(name+'.json'))
        for _ in range(180):
            if child.poll() is not None: break
            if ready(client,name): print(f'{name}: ready on 127.0.0.1:{PORTS[name]}'); return
            time.sleep(1)
        raise RuntimeError(f'{name} failed readiness; see {log}')
    except BaseException:
        if owned(name): shutdown(name)
        elif child.poll() is None: child.terminate()
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['model','api','start','stop','status'])
    parser.add_argument('--profile',choices=['Fast','Reasoning'],default='Fast')
    parser.add_argument('--model',choices=MODELS,default='4B')
    parser.add_argument('--context',type=int,choices=[2048,4096,8192],default=4096)
    parser.add_argument('--layers',type=int,choices=range(100),default=99)
    parser.add_argument('--text-only',action='store_true')
    args=parser.parse_args()
    with lifecycle_lock(), httpx.Client(trust_env=False) as client:
        if args.action=='stop':
            for name in ('api','model'): shutdown(name)
        elif args.action=='status':
            for name in PORTS:
                record=owned(name); print(name, 'ready' if record and ready(client,name) else 'not ready', record[1]['settings'] if record else '')
        else:
            for name in (PORTS if args.action=='start' else [args.action]): start(client,name,args)

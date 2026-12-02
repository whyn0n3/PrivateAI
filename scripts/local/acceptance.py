"""Measure the managed loopback services using synthetic inputs and dedicated accounts."""
import argparse
import base64
import concurrent.futures
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

import httpx
import keyring
from PIL import Image, ImageDraw

from accounts import VAULT
from profile import AI, owned
from benchmarks.quality import run as quality

BASE = 'http://127.0.0.1:8000'
EXE = AI/'clients/v0.1.0-beta.2/PrivateAI-Windows-x64-unsigned.exe'


def session(client, name):
    body = {'name':name,'password':keyring.get_password(VAULT,name),'device':'Local acceptance'}
    return client.post('/api/auth/login',json=body).raise_for_status().json()['access_token']


def stream(client):
    start=time.perf_counter(); first=None; speed=None; text=''
    with client.stream('POST','/v1/chat/completions',json={'messages':[{'role':'user','content':'List the four seasons in English.'}],'stream':True,'max_tokens':96}) as r:
        r.raise_for_status()
        for line in r.iter_lines():
            if line=='data: [DONE]': break
            if not line.startswith('data: '): continue
            chunk=json.loads(line[6:]); part=chunk['choices'][0]['delta'].get('content','')
            if part and first is None: first=time.perf_counter()-start
            text+=part or ''; speed=chunk.get('tokens_per_second',speed)
        assert text.strip() and first is not None
        chat=r.headers['x-chat-id']; queue=float(r.headers['x-queue-wait-ms'])
    client.delete('/api/chats/'+chat).raise_for_status()
    return dict(ttft_s=round(first,3),queue_ms=queue,tokens_s=speed)


def run(label):
    record=owned('model'); assert record and owned('api')
    metrics={'configuration':record[1]['settings']}; done=threading.Event(); samples=[]
    def monitor():
        while not done.is_set():
            values=subprocess.check_output(['nvidia-smi','--query-gpu=memory.used,utilization.gpu,temperature.gpu','--format=csv,noheader,nounits'],text=True)
            samples.append([int(v.strip()) for v in values.split(',')]+[record[0].memory_info().rss//1048576]); done.wait(.5)
    thread=threading.Thread(target=monitor,daemon=True); thread.start()
    try:
        with httpx.Client(base_url=BASE,trust_env=False,timeout=180) as user, httpx.Client(base_url='http://127.0.0.1:8080',trust_env=False,timeout=180) as engine:
            assert user.get('/ready').raise_for_status().json()=={'ready':True,'inference':'llama.cpp'}
            token=session(user,'local-user'); user.headers['Authorization']='Bearer '+token
            metrics['webui']=engine.get('/').status_code
            metrics['models']=[row['id'] for row in engine.get('/v1/models').raise_for_status().json()['data']]
            metrics['quality']=list(quality(user,label,1))
            direct={'model':'chat','messages':[{'role':'user','content':'Explain the difference between RAM and disk in two sentences.'}],'max_tokens':160,'temperature':0,'timings_per_token':True}
            reply=engine.post('/v1/chat/completions',json=direct).raise_for_status().json(); metrics['timings']=reply.get('timings'); metrics['direct_content']=bool(reply['choices'][0]['message'].get('content'))
            metrics['stream']=stream(user)
            with concurrent.futures.ThreadPoolExecutor(2) as pool: metrics['two_clients']=list(pool.map(lambda _:stream(user),range(2)))
            tool={'type':'function','function':{'name':'square','description':'Square one integer','parameters':{'type':'object','properties':{'n':{'type':'integer'}},'required':['n']}}}
            t=time.perf_counter(); response=engine.post('/v1/chat/completions',json={**direct,'messages':[{'role':'user','content':'Use square on 7.'}],'tools':[tool],'tool_choice':'required','parallel_tool_calls':False});metrics['tool_http']=response.status_code
            if response.is_success:
                calls=response.json()['choices'][0]['message'].get('tool_calls',[]); metrics['tool_ok']=bool(calls and calls[0]['function']['name']=='square' and json.loads(calls[0]['function']['arguments'])=={'n':7})
            metrics['tool_s']=round(time.perf_counter()-t,3)
            if record[1]['settings']['vision']:
                image=Image.new('RGB',(320,200),'red'); ImageDraw.Draw(image).rectangle((100,50,220,150), fill='white'); data=io.BytesIO();image.save(data,'JPEG');t=time.perf_counter()
                r=user.post('/api/vision/analyze',json={'jpeg':base64.b64encode(data.getvalue()).decode(),'question':'What is the background color? Answer one English word.'});metrics['vision_http']=r.status_code
                if r.is_success:metrics['vision_ok']='red' in r.json()['answer'].lower()
                metrics['vision_s']=round(time.perf_counter()-t,3)
            with tempfile.TemporaryDirectory() as tmp:
                f=Path(tmp)/'note.txt';f.write_text('The fixture code is ORCHID42.',encoding='utf8');env={**os.environ,'PRIVATEAI_TOKEN':token,'PYTHONIOENCODING':'utf-8'}
                cmd=[str(EXE),'--lang','en','--server',BASE,'ask','Return the fixture code only.','--document',str(f)]
                cli=subprocess.run(cmd,input='yes\n',env=env,capture_output=True,encoding='utf8',errors='replace',timeout=180);metrics['exe_exit']=cli.returncode;metrics['exe_answer']='ORCHID42' in cli.stdout.splitlines()[-1] if cli.stdout else False
            before={row['id'] for row in user.get('/api/chats').json()}
            with user.stream('POST','/v1/chat/completions',json={'stream':True,'max_tokens':512,'messages':[{'role':'user','content':'Count slowly from 1 to 200, one number per line.'}]}) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if line.startswith('data: ') and line!='data: [DONE]' and json.loads(line[6:])['choices'][0]['delta'].get('content'):break
            for _ in range(80):
                if user.get('/api/status').json()['active']==0:break
                time.sleep(.1)
            metrics['cancel_no_history']=before=={row['id'] for row in user.get('/api/chats').json()};metrics['cancel_slot_idle']=user.get('/api/status').json()['active']==0
            user.post('/api/auth/logout',json={}).raise_for_status()
    finally:
        done.set();thread.join(5)
        if samples:metrics['sampled_peak']=dict(zip(['board_vram_mib','gpu_percent','gpu_temp_c','model_rss_mib'],map(max,zip(*samples))))
        path=AI/'logs'/f"accept-{record[1]['settings'].get('model','9B')}-{label}.json";path.write_text(json.dumps(metrics,indent=2),encoding='utf8');print(path)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('label',choices=['text4096','vision4096','vision8192','reasoning']);run(parser.parse_args().label)

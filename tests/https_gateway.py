"""Local TLS acceptance: real Caddy and API, ephemeral CA, no public listeners."""
import json
import secrets
import ssl
import subprocess
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx


def run():
    name = 'pai-tls-' + uuid4().hex[:12]
    def docker(*args, **kwargs):
        return subprocess.run(['docker',*args],check=True,capture_output=True,text=True,timeout=90,**kwargs).stdout.strip()
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        docker('network','create',name)
        containers = []
        try:
            docker('build','-q','-f','server/Dockerfile','-t',name,'.')
            api = docker('run','-d','--name',name+'-api','--network',name,'--network-alias','api','--read-only',
                         '--tmpfs','/data:uid=10001,gid=10001,mode=0700','--cap-drop=ALL','--security-opt=no-new-privileges',
                         '-e','PRIVATEAI_ENV=development','-e','PRIVATEAI_INFERENCE=mock',name)
            containers.append(api)
            image = 'caddy@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0'
            proxy = docker('run','-d','--network',name,'-p','127.0.0.1::443','-p','127.0.0.1::80',
                           '-e','PRIVATEAI_DOMAIN=localhost','-v',str(Path('deploy/Caddyfile').resolve())+':/etc/caddy/Caddyfile:ro',image)
            containers.append(proxy)
            inspected = json.loads(docker('inspect',proxy))[0]['NetworkSettings']['Ports']
            https_port = inspected['443/tcp'][0]['HostPort']; http_port = inspected['80/tcp'][0]['HostPort']
            ca = root/'test-ca.crt'; deadline = time.monotonic()+25
            while not ca.is_file():
                try: docker('cp',proxy+':/data/caddy/pki/authorities/local/root.crt',str(ca))
                except subprocess.CalledProcessError:
                    if time.monotonic()>=deadline: raise
                    time.sleep(.2)
            assert not any(json.loads(docker('inspect',api))[0]['NetworkSettings']['Ports'].values())
            tls = ssl.create_default_context(cafile=str(ca))
            with httpx.Client(base_url='https://localhost:'+https_port,verify=tls,trust_env=False,timeout=5) as client:
                assert client.get('/ready').raise_for_status().json()['inference']=='mock'
                assert client.get('/api/chats').status_code in (401,403)
                assert client.get('/admin/').headers['x-frame-options']=='DENY'
                redirect = client.get('http://localhost:'+http_port+'/admin/')
                assert redirect.status_code==308 and redirect.headers['location'].startswith('https://localhost')
                secret=secrets.token_urlsafe(20)
                docker('exec','-i',api,'python','-c',"import sys;from server.store import database,passwords\nwith database() as db: db.executemany('INSERT INTO users(name,password) VALUES(?,?)',[(n,passwords.hash(sys.stdin.readline().strip())) for n in ('alpha','beta')])",input=secret+'\n'+secret+'\n')
                def login(user):
                    r=client.post('/api/auth/login',json={'name':user,'password':secret}).raise_for_status()
                    return {'Authorization':'Bearer '+r.json()['access_token']}
                alpha,beta=login('alpha'),login('beta')
                result=client.post('/v1/chat/completions',headers=alpha,json={'messages':[{'role':'user','content':'test'}]}).raise_for_status().json()
                assert client.get('/api/chats/'+result['chat_id'],headers=beta).status_code==404
                client.post('/api/auth/logout',headers=alpha).raise_for_status()
                assert client.get('/api/chats',headers=alpha).status_code==401
            print('TLS CA and hostname verified; HTTP redirect, headers, private API port, login, isolation and revocation passed')
        finally:
            for container in reversed(containers): docker('rm','-fv',container)
            docker('network','rm',name)
            subprocess.run(['docker','image','rm',name],capture_output=True)


if __name__ == '__main__': run()

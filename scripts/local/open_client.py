"""Launch the distributed EXE without replacing the user's existing CLI login."""
import os
import subprocess
import httpx
import keyring
from accounts import VAULT
from profile import AI, REPO, owned

if __name__=='__main__':
    base='http://127.0.0.1:8000'
    if not owned('api'): raise SystemExit('Start the local test API first')
    with httpx.Client(base_url=base,trust_env=False,timeout=15) as client:
        password=keyring.get_password(VAULT,'local-user')
        login=client.post('/api/auth/login',json={'name':'local-user','password':password,'device':'Local Windows TUI'}).raise_for_status()
        token=login.json()['access_token']
        try:
            executable = REPO / "dist/PrivateAI-Windows-x64.exe"
            if not executable.is_file():
                executable = AI/'clients/v0.1.0-beta.2/PrivateAI-Windows-x64-unsigned.exe'
            subprocess.run([str(executable),'--server',base,'tui'],
                           env={**os.environ,'PRIVATEAI_TOKEN':token},check=True)
        finally:
            client.post('/api/auth/logout',json={},headers={'Authorization':'Bearer '+token})

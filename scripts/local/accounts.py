"""Provision only the dedicated test database. Never print or log credentials."""
import argparse
import getpass
import os
from pathlib import Path
import secrets
import sys

import keyring

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from server.store import database, initialize, passwords

VAULT = 'PrivateAI:local-4060-test'


def provision(generated=False):
    local = Path(os.environ['LOCALAPPDATA'])/'PrivateAI/obsidian-local-4060'
    local.mkdir(parents=True,exist_ok=True)
    for key in ('PRIVATEAI_DATABASE_URL','PRIVATEAI_DATABASE_URL_FILE'): os.environ.pop(key,None)
    os.environ['PRIVATEAI_DB'] = str(local/'test.sqlite3')
    initialize()
    for name,admin in [('local-admin',1),('local-user',0)]:
        with database() as db:
            if db.execute('SELECT 1 FROM users WHERE name=?',(name,)).fetchone(): continue
            secret = secrets.token_urlsafe(24) if generated else getpass.getpass(f'Password for {name} (12–128): ')
            if not 12<=len(secret)<=128: raise ValueError('Expected 12–128 characters')
            db.execute('INSERT INTO users(name,password,admin) VALUES(?,?,?)',(name,passwords.hash(secret),admin))
            keyring.set_password(VAULT,name,secret)
        print('Created',name)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--generate',action='store_true')
    provision(parser.parse_args().generate)

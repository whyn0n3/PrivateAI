"""Exercise the shipped Compose overlay and POSIX backup/restore scripts on synthetic data."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4


def run():
    source = Path(__file__).resolve().parents[1]
    bash = shutil.which('bash') if os.name != 'nt' else str(Path(os.environ['ProgramFiles'])/'Git/bin/bash.exe')
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        for name in ('server','shared','admin','deploy'):
            shutil.copytree(source/name,root/name,ignore=shutil.ignore_patterns('.env','.secrets','backups','__pycache__'))
        shutil.copyfile(source/'.dockerignore',root/'.dockerignore')
        cwd = root/'deploy'; project='pai-ops-'+uuid4().hex[:10]
        env={**os.environ,'COMPOSE_PROJECT_NAME':project,'COMPOSE_FILE':'docker-compose.yml:postgres.yml',
             'COMPOSE_PATH_SEPARATOR':':','PRIVATEAI_DOMAIN':'localhost','PRIVATEAI_MODEL':'chat',
             'PRIVATEAI_ENGINE_URL':'http://127.0.0.1:9','MSYS_NO_PATHCONV':'1'}
        def cmd(*args):
            return subprocess.check_output(args,cwd=cwd,env=env,timeout=120,text=True).strip()
        def compose(*args): return cmd('docker','compose',*args)
        try:
            cmd(bash,'prepare_postgres.sh'); cmd(bash,'prepare_postgres.sh')
            compose('up','--build','--wait','-d','api')
            compose('exec','-T','api','python','-c',"from server.store import database\nwith database() as db: db.execute(\"insert into users(name,password) values('sample','unusable')\")")
            backup=cmd(bash,'backup.sh').splitlines()[-1]
            assert (cwd/backup).is_file()
            size = (cwd/backup).stat().st_size
            compose('exec','-T','api','python','-c',f"from server.backup_status import latest; r=latest(); assert r['backend']=='postgresql' and r['size']=={size}")
            compose('exec','-T','api','python','-c',"from server.store import database\nwith database() as db: db.execute(\"delete from users where name='sample'\")")
            cmd(bash,'restore.sh',backup)
            def sql(db,query): return compose('exec','-T','-u','postgres','db','psql','-U','privateai','-d',db,'-Atc',query)
            restored=sql('privateai',"select datname from pg_database where datname like 'privateai_restore_%'")
            assert sql(restored,'select name from users')=='sample'
            assert sql('privateai','select count(*) from users')=='0'
            print('Compose: migrations, idempotent credentials, pg_dump and restore into separate DB verified')
        finally: compose('down','--volumes','--rmi','local')


if __name__=='__main__': run()

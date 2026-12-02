import hashlib
from pathlib import Path
import subprocess
import sys
import tarfile


def test_archive_contains_only_committed_runtime_files(tmp_path):
    script = Path(__file__).resolve().parents[1]/'build-scripts/server-package.py'
    def git(*args):
        subprocess.run(['git',*args],cwd=tmp_path,check=True,capture_output=True)
    git('init','-q')
    contents = {'server/app.py':'original', 'shared/version.py':'version', 'deploy/bootstrap.sh':'plan',
                'deploy/docker-compose.yml':'services: {}', 'deploy/.env':'private',
                'server/sample.sqlite3':'private', 'server/tests/test_demo.py':'test'}
    for name, text in contents.items():
        path = tmp_path/name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text,'utf8')
    git('add','--','.')
    git('-c','user.name=fixture','-c','user.email=fixture@localhost','commit','-qm','fixture')
    (tmp_path/'server/app.py').write_text('uncommitted','utf8')
    (tmp_path/'server/untracked.py').write_text('private','utf8')
    output=tmp_path/'out'
    subprocess.run([sys.executable,str(script),str(output)],cwd=tmp_path,check=True)
    with tarfile.open(output/'PrivateAI-Server.tar.gz') as archive:
        assert set(archive.getnames()) == {'PrivateAI/'+name for name in list(contents)[:4]}
        with archive.extractfile('PrivateAI/server/app.py') as file:
            assert file.read() == b'original'
        assert archive.getmember('PrivateAI/deploy/bootstrap.sh').mode == 0o755
    for row in (output/'SHA256SUMS').read_text().splitlines():
        digest, name = row.split()
        assert hashlib.sha256((output/name).read_bytes()).hexdigest() == digest

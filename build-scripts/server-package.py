"""Build a reproducible, allowlisted server source archive from committed Git blobs."""
import argparse
import gzip
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile


def members() -> list[str]:
    patterns = ['server/*.py', 'server/**/*.py', 'server/Dockerfile', 'server/requirements.txt',
                'shared/*.py', 'admin/*.html', 'admin/*.js', 'admin/*.css', 'deploy/*.sh',
                'deploy/*.yml', 'deploy/Caddyfile', '.dockerignore', 'build-scripts/stage-release.py',
                'docs/SERVER_SETUP.md', 'docs/FIRST_SERVER.md', 'docs/POSTGRES.md', 'docs/SERVER_ACCEPTANCE.md',
                'docs/MODEL_SETUP.md', 'docs/MODEL_SELECTION.md', 'docs/SECURITY.md', 'docs/BACKUP_RESTORE.md']
    # Restrict the Git query itself to shipping roots. Never walk a working directory.
    paths = subprocess.check_output(['git','ls-tree','-r','--name-only','HEAD','--','server','shared','admin','deploy',
                                     'docs','.dockerignore','build-scripts/stage-release.py'],text=True).splitlines()
    from fnmatch import fnmatchcase
    return sorted(p for p in paths if not p.startswith('server/tests/') and not any(
        part.startswith('.') or part in {'build','dist','__pycache__','node_modules'} for part in Path(p).parts[1:])
        and any(fnmatchcase(p,pat) for pat in patterns))


def package(output: Path) -> None:
    paths = members()
    if not {'server/app.py','deploy/bootstrap.sh','deploy/docker-compose.yml','shared/version.py'} <= set(paths):
        raise ValueError('Не хватает обязательных компонентов в коммите')
    output.mkdir(parents=True, exist_ok=True)
    archive = output/'PrivateAI-Server.tar.gz'
    with archive.open('wb') as raw, gzip.GzipFile(filename='', mode='wb',fileobj=raw,mtime=0) as compressed:
        with tarfile.open(fileobj=compressed,mode='w|') as tar:
            for name in paths:
                content = subprocess.check_output(['git','show','HEAD:'+name])
                info = tarfile.TarInfo('PrivateAI/'+name)
                info.mode = 0o755 if name.endswith('.sh') else 0o644
                info.size = len(content)
                tar.addfile(info, io.BytesIO(content))
    with tarfile.open(archive) as tar:
        if tar.getnames() != ['PrivateAI/'+p for p in paths] or not all(m.isfile() for m in tar):
            raise ValueError('Состав архива не совпадает со списком поставки')
    installer = output/'PrivateAI-Install.sh'
    installer.write_bytes(subprocess.check_output(['git','show','HEAD:deploy/bootstrap.sh']))
    sums = []
    for artifact in (archive, installer):
        with artifact.open('rb') as stream:
            sums.append(hashlib.file_digest(stream,'sha256').hexdigest()+'  '+artifact.name)
    (output/'SHA256SUMS').write_text('\n'.join(sums)+'\n',encoding='ascii')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    package(parser.parse_args().output)

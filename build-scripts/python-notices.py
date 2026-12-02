"""Generate a license inventory from the installed runtime dependencies, not the whole venv."""
import argparse
from collections import deque
from importlib.metadata import distribution
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


def notices(files):
    pending = deque(Requirement(line) for file in files for line in file.read_text('utf8').splitlines()
                    if line.strip() and not line.startswith('#'))
    seen = set()
    packages = {}
    while pending:
        req = pending.popleft()
        if req.marker and not req.marker.evaluate():
            continue
        name = canonicalize_name(req.name)
        key = name, frozenset(req.extras)
        if key in seen:
            continue
        seen.add(key)
        dist = distribution(req.name)
        if req.specifier and dist.version not in req.specifier:
            raise ValueError(f'{req}: installed {dist.version}')
        packages[name] = dist
        for raw in dist.requires or []:
            child = Requirement(raw)
            if not child.marker or any(child.marker.evaluate({**default_environment(), 'extra': extra}) for extra in {'', *req.extras}):
                child.marker = None
                pending.append(child)
    for name, dist in sorted(packages.items()):
        md = dist.metadata
        license_name = md.get('License-Expression') or md.get('License') or ', '.join(
            entry.split(' :: ')[-1] for entry in md.get_all('Classifier', []) if entry.startswith('License ::'))
        yield f'\n=== {md["Name"]} {dist.version} ===\n{license_name or "See included license text"}\n'
        candidates = [f for f in dist.files or [] if f.name.lower().startswith(('license','licence','copying','notice','authors'))
                      and f.suffix.lower() in ('','.txt','.md','.rst')]
        if not candidates and not license_name:
            raise ValueError(f'Missing license metadata and text: {name}')
        for candidate in sorted(candidates):
            yield f'\n{candidate}\n' + dist.locate_file(candidate).read_text('utf8', errors='replace') + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    parser.add_argument('requirements', nargs='+', type=Path)
    args = parser.parse_args()
    with args.output.open('w', encoding='utf8') as output:
        output.writelines(notices(args.requirements))

"""Check local links in published user guides and section coverage of the matrix."""
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit


def verify(root: Path) -> None:
    errors = []
    for guide in [root / 'README.md', *sorted((root / 'docs').glob('*.md'))]:
        for link in re.findall(r'\]\(([^)\s]+)\)', guide.read_text(encoding='utf-8')):
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = (guide.parent / unquote(url.path)).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                errors.append(f'{guide.relative_to(root)}: {link}')
    spec = (root / 'MASTER_SPEC.md').read_text(encoding='utf-8')
    for path in re.findall(r'^- (docs/[A-Z_]+\.md) —', spec, re.M):
        if not (root / path).is_file():
            errors.append('Отсутствует обязательное руководство: ' + path)
    matrix = (root / 'docs/COMPLIANCE.md').read_text(encoding='utf-8')
    numbers = [str(i) for i in range(1, 37)]
    if re.findall(r'^## (\d+)\.', spec, re.M) != numbers or re.findall(r'^\| (\d+) \|', matrix, re.M) != numbers:
        errors.append('Нумерация 36 разделов в спецификации или матрице нарушена')
    covered = set()
    for group in re.findall(r'^\| (§[^|]+)\|',matrix,re.M):
        for first,last in re.findall(r'§(\d+)(?:–§(\d+))?',group):
            covered.update(range(int(first),int(last or first)+1))
    if covered != set(range(1,37)):
        errors.append('Не все разделы получили предарендный статус')
    if errors:
        raise ValueError('\n'.join(errors))


if __name__ == '__main__':
    verify(Path(__file__).resolve().parents[1])
    print('Local guide links and all 36 specification sections verified')

from collections.abc import Callable
from pathlib import Path
from cli.language import text as tr

import httpx


def snapshot(files: list[Path]) -> list[tuple[str, str]]:
    if not 1 <= len(files) <= 4:
        raise ValueError(tr('Выберите от одного до четырёх документов', 'Select one to four documents'))
    documents = []
    for file in files:
        if (file.suffix.lower() not in ('.txt', '.md') or not file.is_file()
                or any(p.is_symlink() or p.is_junction() for p in (file, *file.absolute().parents))):
            raise ValueError(tr('Доступны только явно выбранные обычные TXT и Markdown без ссылок', 'Select regular TXT or Markdown documents without links'))
        with file.open('rb') as stream:
            raw = stream.read(8193)
        if len(raw) > 8192:
            raise ValueError(tr('Документ больше 8192 байт', 'Document exceeds 8192 bytes'))
        text = raw.decode('utf-8-sig')
        if len(text) > 2048 or '\x00' in text:
            raise ValueError(tr('Нужен текст UTF-8 до 2048 символов', 'UTF-8 text up to 2048 characters required'))
        documents.append((file.name, text))
    return documents


def analyze(client: httpx.Client, goal: str, documents: list[tuple[str, str]],
            progress: Callable[[str], None]) -> str:
    # Model-supplied indices address immutable snapshots, never paths or commands.
    names = [name for name, _ in documents]
    seen: set[int] = set()
    observations: list[dict[str, int | str]] = []
    for number in range(1, len(documents) + 2):
        data = {'goal': goal, 'documents': names, 'observations': observations}
        result = client.post('/api/agent/step', json=data).raise_for_status().json()
        if not isinstance(result, dict) or set(result) - {'tool', 'document', 'report'}:
            raise ValueError(tr('Недопустимый ответ агента', 'Invalid agent response'))
        if result.get('tool') == 'finish':
            report = result.get('report')
            if not isinstance(report, str) or not report.strip() or len(report) > 8192:
                raise ValueError(tr('Недопустимый отчёт', 'Invalid report'))
            progress(f'Шаг {number} · finish')
            return report
        index = result.get('document')
        if (result.get('tool') != 'read_document' or type(index) is not int
                or not 1 <= index <= len(documents) or index in seen):
            raise ValueError(tr('Неизвестный, повторный или неразрешённый вызов', 'Unknown, repeated or unauthorized tool call'))
        seen.add(index)
        name, text = documents[index - 1]
        progress(f'Шаг {number} · read_document · {name}')
        observations.append({'document': index, 'text': text})
    raise ValueError(tr('Исчерпан лимит шагов', 'Step limit reached'))

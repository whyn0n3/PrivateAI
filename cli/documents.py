from pathlib import Path
from cli.language import text as tr

from shared.document import Document


def read_document(path: Path) -> Document:
    if not path.is_file():
        raise ValueError(tr('Выберите обычный файл', 'Select a regular file'))
    with path.open('rb') as source:
        content = source.read(8193)
    if len(content) > 8192:
        raise ValueError(tr('Документ больше 8192 байт', 'Document exceeds 8192 bytes'))
    return Document(name=path.name, text=content.decode('utf-8-sig'))

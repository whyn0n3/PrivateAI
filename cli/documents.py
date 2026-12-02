from pathlib import Path

from shared.document import Document


def read_document(path: Path) -> Document:
    if not path.is_file():
        raise ValueError('Выберите обычный файл')
    with path.open('rb') as source:
        content = source.read(8193)
    if len(content) > 8192:
        raise ValueError('Документ больше 8192 байт')
    return Document(name=path.name, text=content.decode('utf-8-sig'))

"""Expose only the receipt for the last completed backup, never the archive."""
import argparse
import os
import tempfile
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Receipt(BaseModel):
    model_config = ConfigDict(strict=True, extra='forbid')
    backend: Literal['sqlite', 'postgresql']
    size: int = Field(gt=0)
    completed_at: int = Field(gt=0)


def location():
    return Path(os.environ.get('PRIVATEAI_DB', 'privateai.sqlite3')).resolve().parent / 'backup-status.json'


def record(backend, size):
    receipt = Receipt(backend=backend, size=size, completed_at=int(time.time()))
    target = location()
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        temp.write_text(receipt.model_dump_json(), encoding='utf8')
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def latest():
    try:
        with location().open('rb') as stream:
            data = stream.read(513)
        if len(data) > 512:
            raise ValueError('Некорректная отметка резервного копирования')
        return Receipt.model_validate_json(data).model_dump()
    except FileNotFoundError:
        return None


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('backend', choices=['sqlite', 'postgresql'])
    parser.add_argument('size', type=int)
    args = parser.parse_args()
    record(args.backend, args.size)

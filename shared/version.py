"""Versions accepted by the private update channel (including the first preview)."""
import re

BETA = '0.1.0-beta.3'
VERSION_PATTERN = r'^(?:0\.1\.0-beta\.[123]|(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2})$'


def version_key(value: str) -> tuple[int, int, int, int]:
    if not re.fullmatch(VERSION_PATTERN, value):
        raise ValueError('Недопустимая версия выпуска')
    major, minor, patch = map(int, value.partition('-')[0].split('.'))
    return major, minor, patch, int(value[-1]) if '-beta.' in value else 4

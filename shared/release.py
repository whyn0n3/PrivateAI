from typing import Literal
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

_build_version = Path(__file__).with_name('release-version.txt')
VERSION = _build_version.read_text('ascii').strip() if _build_version.exists() else '0.1.0'
VERSION_PATTERN = r'^(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})$'


class Artifact(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    size: int = Field(gt=0, le=512*1024*1024)
    sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class Release(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: str = Field(pattern=VERSION_PATTERN)
    changelog: str = Field(max_length=32768)
    windows: Artifact
    android: Artifact


Platform = Literal['windows','android']
NAMES = {'windows':'PrivateAI-Windows-x64.exe','android':'PrivateAI-Android.apk'}

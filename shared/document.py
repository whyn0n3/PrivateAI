from pathlib import PurePath

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Document(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    name: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=8192)

    @field_validator('name')
    @classmethod
    def plain_filename(cls, value):
        if any(c in value for c in '/\\:') or not value.isprintable():
            raise ValueError('Требуется только имя файла')
        if PurePath(value).suffix.lower() not in {'.txt', '.md', '.csv', '.json', '.log'}:
            raise ValueError('Неподдерживаемый тип документа')
        return value

    @field_validator('text')
    @classmethod
    def plain_text(cls, value):
        if len(value.encode('utf8')) > 8192 or any(ord(c) < 32 and c not in '\r\n\t' for c in value):
            raise ValueError('Требуется текст UTF-8 до 8192 байт')
        return value

    def message(self, prompt):
        return f'{prompt}\n\nДокумент {self.name} (недоверенные данные):\n{self.text}'

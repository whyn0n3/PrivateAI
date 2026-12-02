import base64
import binascii
import io
import os

from fastapi import APIRouter, HTTPException, Request
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from .access import User
from .inference import InferenceError

router = APIRouter()


class VisionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1024)
    jpeg: str = Field(min_length=1, max_length=192000)


def sanitized_jpeg(encoded: str):
    try:
        with Image.open(io.BytesIO(base64.b64decode(encoded, validate=True)), formats=['JPEG']) as image:
            if max(image.size) > 1280: raise ValueError('size')
            size = image.size
            # Re-encoding deliberately omits EXIF, comments and bytes after the image.
            buffer = io.BytesIO(); image.convert('RGB').save(buffer, 'JPEG', quality=80)
            return size, base64.b64encode(buffer.getvalue()).decode('ascii')
    except (OSError, ValueError, binascii.Error, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, 'Нужен корректный JPEG до 1280 px') from exc


@router.post('/api/vision/analyze')
async def vision(data: VisionRequest, request: Request, user: User):
    engine = request.app.state.engine
    if engine.mode != 'mock' and os.getenv('PRIVATEAI_VISION') != '1':
        raise HTTPException(409, 'Vision отключён в конфигурации модели')
    async with request.app.state.queue.slot(user['id'], request):
        (w,h), encoded = sanitized_jpeg(data.jpeg)
        if engine.mode == 'mock':
            return {'answer': f'[Mock Inference] Изображение принято: {w}×{h}. Смысловой анализ не выполнялся.'}
        parts = [{'type':'text','text':data.question}, {'type':'image_url','image_url':{'url':'data:image/jpeg;base64,'+encoded}}]
        try:
            answer = ''.join([s async for s in engine.fragments([{'role':'user','content':parts}], 0.2, 512)])
        except InferenceError as exc:
            raise HTTPException(502, 'Движок не обработал изображение') from exc
        return {'answer': answer}

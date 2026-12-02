import base64
import io
import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageOps
from cli.language import text as tr


def prepare(path: Path) -> bytes:
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError(tr('Выберите PNG/JPEG до 16 МиБ', 'Select a PNG/JPEG up to 16 MiB'))
    with Image.open(path, formats=['PNG','JPEG']) as source:
        if source.width * source.height > 24000000: raise ValueError(tr('Изображение слишком велико', 'Image too large'))
        image = ImageOps.exif_transpose(source).convert('RGB')
    image.thumbnail((1280,1280))
    while True:
        out = io.BytesIO(); image.save(out, 'JPEG', quality=80)
        if out.tell() <= 144000: return out.getvalue()
        image.thumbnail((max(1, image.width*3//4), max(1, image.height*3//4)))


def analyze(client, path, question):
    import tkinter as tk
    from tkinter import ttk
    from PIL import ImageTk
    payload = prepare(path)
    root = tk.Tk(); root.title(tr('PrivateAI · Разрешение на отправку', 'PrivateAI · Confirm upload'))
    image = Image.open(io.BytesIO(payload)); image.thumbnail((800,500)); preview = ImageTk.PhotoImage(image)
    ttk.Label(root, image=preview).pack(); ttk.Label(root, text=f'{client.base_url}\n{question}', wraplength=700).pack()
    accepted = False
    def allow():
        nonlocal accepted
        accepted = True; root.destroy()
    cancel = ttk.Button(root,text=tr('Отмена','Cancel'),command=root.destroy); cancel.pack(); cancel.focus_set()
    ttk.Button(root,text=tr('Передать показанное изображение','Send the displayed image'),command=allow).pack()
    root.bind('<Escape>', lambda _:root.destroy()); root.mainloop()
    if not accepted: return tr('Отменено','Cancelled')
    return client.post('/api/vision/analyze',json={'question':question,'jpeg':base64.b64encode(payload).decode('ascii')}).raise_for_status().json()['answer']


def recognize(path: Path, words=False) -> str:
    if os.name != 'nt':
        raise ValueError(tr('Для локального OCR требуется Windows 10/11', 'Local OCR requires Windows 10/11'))
    with tempfile.TemporaryDirectory() as directory:
        image = Path(directory) / 'input.jpg'
        image.write_bytes(prepare(path))
        shell = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        try:
            command = [str(shell), '-NoProfile', '-NonInteractive', '-File',
                       str(Path(__file__).with_name('ocr.ps1')), '-ImagePath', str(image)]
            if words:
                with Image.open(path) as source:
                    width, height = source.size
                    if source.getexif().get(274) in (5, 6, 7, 8):
                        width, height = height, width
                command.extend(['-SourceWidth', str(width), '-SourceHeight', str(height)])
            result = subprocess.run(command,
                                    capture_output=True, timeout=30, check=True)
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
            raise ValueError(tr('Не удалось распознать текст. Проверьте языковой пакет OCR Windows.', 'Recognition failed. Check the Windows OCR language pack.')) from exc
        return result.stdout.decode('utf-8-sig').strip()

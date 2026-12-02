import base64
import io
from pathlib import Path

from PIL import Image, ImageOps


def prepare(path: Path) -> bytes:
    if not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Выберите PNG/JPEG до 16 МиБ')
    with Image.open(path, formats=['PNG','JPEG']) as source:
        if source.width * source.height > 24000000: raise ValueError('Изображение слишком велико')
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
    root = tk.Tk(); root.title('PrivateAI · Разрешение на отправку')
    image = Image.open(io.BytesIO(payload)); image.thumbnail((800,500)); preview = ImageTk.PhotoImage(image)
    ttk.Label(root, image=preview).pack(); ttk.Label(root, text=f'{client.base_url}\n{question}', wraplength=700).pack()
    accepted = False
    def allow():
        nonlocal accepted
        accepted = True; root.destroy()
    cancel = ttk.Button(root,text='Отмена',command=root.destroy); cancel.pack(); cancel.focus_set()
    ttk.Button(root,text='Передать показанное изображение',command=allow).pack()
    root.bind('<Escape>', lambda _:root.destroy()); root.mainloop()
    if not accepted: return 'Отменено'
    return client.post('/api/vision/analyze',json={'question':question,'jpeg':base64.b64encode(payload).decode('ascii')}).raise_for_status().json()['answer']

"""Local Windows UIA controller. The API has no route into this process."""
import ctypes
import multiprocessing as mp
import os
import time
from ctypes import wintypes


def controls(hwnd, pid):
    from pywinauto import Desktop
    window = Desktop(backend='uia').window(handle=hwnd).wrapper_object()
    if window.process_id() != pid:
        raise ValueError('Окно изменилось')
    result = []
    for item in window.descendants():
        info = item.element_info
        if info.control_type not in ('Button', 'Edit') or item.process_id() != pid:
            continue
        if info.element.CurrentIsPassword or not item.is_visible() or not item.is_enabled():
            continue
        rid = tuple(info.element.GetRuntimeId())
        rect = item.rectangle()
        result.append((rid, info.control_type, info.name[:80], (rect.left, rect.top, rect.right, rect.bottom), item))
        if len(result) >= 100:
            break
    return result


def worker(channel, op, args):
    try:
        from pywinauto import Desktop
        if op == 'windows':
            payload = [(w.handle, w.process_id(), w.window_text()[:100]) for w in Desktop(backend='uia').windows()
                       if w.window_text() and w.process_id() != args[0]]
        else:
            hwnd, pid = args[:2]
            items = controls(hwnd, pid)
            if op == 'inspect':
                payload = [row[:4] for row in items]
            else:
                rid, kind, name, bounds = args[2]
                match = next((row for row in items if row[:3] == (rid, kind, name)), None)
                if not match:
                    raise ValueError('Элемент изменился: обновите список')
                element = match[-1]
                if op == 'invoke' and kind == 'Button':
                    element.iface_invoke.Invoke()
                    payload = 'UIA Invoke выполнен. Проверьте новое состояние окна.'
                elif op == 'fill' and kind == 'Edit':
                    element.iface_value.SetValue(args[3])
                    if element.iface_value.CurrentValue != args[3]:
                        raise ValueError('Значение поля не подтверждено')
                    payload = 'Текст подтверждён чтением поля через UIA.'
                elif op in ('mouse', 'keyboard'):
                    payload = native_input(hwnd, pid, element, kind, op, args[3])
                else:
                    raise ValueError('Действие не соответствует типу элемента')
        channel.send((True, payload))
    except Exception as exc:
        channel.send((False, f'{type(exc).__name__}: {exc}'))
    finally:
        channel.close()


def native_input(window, pid, element, kind, op, text):
    """Address messages to a verified native control; never type into the foreground."""
    user32 = ctypes.windll.user32
    child = element.handle
    target_pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(child, ctypes.byref(target_pid))
    if not child or target_pid.value != pid or not user32.IsChild(window, child):
        raise ValueError('У элемента нет отдельного HWND выбранного окна')
    def send(message, key, value=0):
        result = ctypes.c_size_t()
        if not user32.SendMessageTimeoutW(child, message, key, value, 2, 300, ctypes.byref(result)):
            raise ValueError('Элемент не подтвердил обработку сообщения')
    if op == 'mouse' and kind == 'Button':
        rect = wintypes.RECT()
        if not user32.GetClientRect(child, ctypes.byref(rect)):
            raise ValueError('Не удалось определить границы кнопки')
        point = (rect.right // 2) | ((rect.bottom // 2) << 16)
        send(0x201, 1, point); send(0x202, 0, point)
        return 'Нажатие передано выбранной кнопке.'
    if op == 'keyboard' and kind == 'Edit' and len(text) <= 256 and text.isprintable():
        # Send printable UTF-16 units only. Do not synthesize global shortcuts.
        send(0xB1, 0, -1)
        encoded = text.encode('utf-16le')
        for i in range(0, len(encoded), 2):
            send(0x102, int.from_bytes(encoded[i:i+2], 'little'))
        if element.iface_value.CurrentValue != text:
            raise ValueError('Введённый текст не подтверждён чтением поля')
        return 'Клавиатурный ввод подтверждён чтением поля.'
    raise ValueError('Требуется кнопка или обычное поле и 1–256 печатных символов')


def propose(channel, server, token, goal, target, verified):
    import httpx
    from shared.computer import parser
    try:
        with httpx.Client(base_url=server, trust_env=False, timeout=30, headers={'Authorization': 'Bearer ' + token}) as client:
            response = client.post('/api/agent/computer', json={'goal': goal, 'target': {'kind': target[1], 'name': target[2]}, 'verified': verified})
            action = parser.validate_python(response.raise_for_status().json())
            expected = 'fill' if target[1] == 'Edit' else 'invoke'
            if action.tool != 'finish' and (verified or action.tool != expected):
                raise ValueError('Действие не соответствует выбранной цели')
            channel.send((True, action.model_dump()))
    except Exception as exc:
        channel.send((False, str(exc)))
    finally:
        channel.close()


def panel(server=None, token=None):
    if os.name != 'nt':
        raise ValueError('Для Computer Use требуется Windows')
    import tkinter as tk
    from tkinter import messagebox, ttk
    user32 = ctypes.windll.user32
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    root = tk.Tk()
    root.title('PrivateAI · Computer Use')
    root.configure(bg='#111827', padx=14, pady=12)
    root.attributes('-topmost', True)
    root.resizable(False, False)
    hotkey = 0x502
    import threading
    stopped, ready, registered = threading.Event(), threading.Event(), threading.Event()
    shutdown = threading.Event()

    def listen():
        if not user32.RegisterHotKey(None, hotkey, 0x4003, 0x7B):
            ready.set(); return
        registered.set(); ready.set()
        try:
            msg = wintypes.MSG()
            while not shutdown.wait(.02):
                if user32.PeekMessageW(ctypes.byref(msg), None, 0x312, 0x312, 1):
                    stopped.set(); return
        finally:
            user32.UnregisterHotKey(None, hotkey)

    listener = threading.Thread(target=listen, daemon=True); listener.start()
    ready.wait(2)
    if not registered.is_set():
        shutdown.set()
        root.destroy()
        raise ValueError('Ctrl+Alt+F12 недоступна. Панель не запущена.')
    context = mp.get_context('spawn')
    process = receiver = None
    pending = ''
    started = time.monotonic()
    deadline = 0.0
    operations = 0
    paused = False
    plan = None
    windows, items, borders = [], [], []
    status = tk.StringVar(value='Выберите одно окно')
    clock = tk.StringVar()
    title = tk.Label(root, text='◈  PRIVATE AI   /   COMPUTER USE', fg='#22d3ee', bg='#111827', font=('Segoe UI', 12, 'bold'))
    title.pack(anchor='w')
    ttk.Label(root, textvariable=clock).pack(fill='x')
    window_box = ttk.Combobox(root, state='readonly', width=48)
    item_box = ttk.Combobox(root, state='readonly', width=48)
    window_box.pack(fill='x', pady=4); item_box.pack(fill='x', pady=4)
    text = ttk.Entry(root)
    text.pack(fill='x')
    method = tk.BooleanVar(value=False)
    ttk.Checkbutton(root, text='Адресные сообщения мыши / клавиатуры', variable=method).pack(anchor='w')
    ttk.Label(root, textvariable=status, wraplength=380).pack(fill='x', pady=5)
    bar = ttk.Frame(root); bar.pack(fill='x')

    def clear_borders():
        while borders:
            borders.pop().destroy()

    def outline(_=None):
        clear_borders()
        index = item_box.current()
        if index < 0 or paused:
            return
        x, y, r, b = items[index][3]
        for left, top, width, height in [(x,y,r-x,2),(x,b-2,r-x,2),(x,y,2,b-y),(r-2,y,2,b-y)]:
            if width <= 0 or height <= 0:
                continue
            strip = tk.Toplevel(root); strip.overrideredirect(True); strip.attributes('-topmost', True)
            strip.configure(bg='#22d3ee'); strip.geometry(f'{width}x{height}')
            strip.update_idletasks()
            handle = user32.GetParent(strip.winfo_id()) or strip.winfo_id()
            user32.SetWindowLongW(handle, -20, user32.GetWindowLongW(handle,-20) | 0x08080020)
            user32.SetWindowPos(handle,-1,left,top,width,height,0x0010)
            borders.append(strip)
        snapshot = list(borders)
        def fade(alpha):
            for strip in snapshot:
                if strip.winfo_exists(): strip.attributes('-alpha', alpha)
        for delay, alpha in [(200,.8),(400,.5),(600,.25)]:
            root.after(delay, lambda a=alpha: fade(a))
        root.after(800, lambda: clear_borders() if snapshot == borders else None)

    def cancel():
        nonlocal process, receiver
        if process:
            if process.is_alive(): process.terminate()
            process.join(timeout=.25)
            if not process.is_alive(): process.close()
            process = None
        if receiver:
            receiver.close(); receiver = None
        clear_borders()

    def stop():
        shutdown.set(); cancel(); root.destroy()

    def pause():
        nonlocal paused, plan
        plan = None
        paused = not paused
        cancel(); status.set('Пауза' if paused else 'Готово'); pause_button.configure(text='Продолжить' if paused else 'Пауза')

    def start(op):
        nonlocal process, receiver, pending, deadline, plan
        if paused or process:
            return
        target_worker = worker
        if op == 'windows':
            args = [os.getpid()]; items.clear(); item_box.set(''); item_box.configure(values=[])
        else:
            i = window_box.current()
            if i < 0: return
            args = list(windows[i][:2])
            if op == 'inspect':
                items.clear(); item_box.set(''); item_box.configure(values=[])
            else:
                j = item_box.current()
                if j < 0: return
                target = items[j]
                if op in ('plan', 'report'):
                    if op == 'plan':
                        goal = text.get().strip()
                        if not 1 <= len(goal) <= 256: status.set('Введите задачу (1–256 символов)'); return
                        if not messagebox.askyesno('Передать модели?', f'{server}\n{target[1]}: {target[2]}\nЗадача: {goal}', parent=root): return
                        plan = (tuple(args), target, goal)
                    if not plan or plan[:2] != (tuple(args), target) or stopped.is_set(): return
                    args = (server, token, plan[2], target, op == 'report'); target_worker = propose
                else:
                    action = 'invoke' if target[1] == 'Button' else 'fill'
                    if op == 'suggested':
                        if not plan or plan[:2] != (tuple(args), target): return
                    else:
                        plan = None
                        if method.get(): action = 'mouse' if target[1] == 'Button' else 'keyboard'
                    detail = f'{action} · {windows[i][2]} · {target[1]} {target[2]}'
                    if action in ('fill', 'keyboard'): detail += '\nТекст: ' + text.get()
                    if not messagebox.askyesno('Разрешить действие?', detail, parent=root): plan = None; return
                    if paused or stopped.is_set() or not root.winfo_exists(): return
                    op = action; args.extend([target, text.get()]); clear_borders()
        pending = op; status.set('Выполняется: ' + op); deadline = time.monotonic() + 12
        receiver, sender = context.Pipe(duplex=False)
        process_args = (sender, op, args) if target_worker is worker else (sender, *args)
        process = context.Process(target=target_worker, args=process_args, daemon=True)
        process.start(); sender.close()

    def tick():
        nonlocal operations, plan
        if stopped.is_set():
            stop(); return
        clock.set(f'Операций: {operations}   ·   {int(time.monotonic()-started)} с   ·   Стоп: Ctrl+Alt+F12')
        if process and receiver.poll():
            try: ok, data = receiver.recv()
            except EOFError: ok, data = False, 'Процесс завершился без результата'
            cancel()
            if ok and pending == 'windows':
                windows[:] = data; window_box.set(''); window_box.configure(values=[f'{w[2]} · {w[1]}' for w in data]); status.set('Выберите окно')
            elif ok and pending == 'inspect':
                items[:] = data; item_box.configure(values=[f'{i+1}. {v[1]} · {v[2]}' for i,v in enumerate(data)]); status.set(f'Найдено элементов: {len(data)}')
            elif ok and pending in ('plan', 'report'):
                if data['tool'] == 'finish': status.set(data['report']); plan = None
                elif plan:
                    if data['tool'] == 'fill': text.delete(0,'end'); text.insert(0,data['text'])
                    start('suggested')
            else:
                operations += int(ok); status.set(str(data)[:200])
                if ok and plan and pending == 'fill': start('report')
                elif ok and plan and pending == 'invoke':
                    if messagebox.askyesno('Проверка результата', 'Целевое окно достигло ожидаемого состояния?', parent=root): start('report')
                    else: plan = None
                else: plan = None
        elif process and time.monotonic() > deadline:
            cancel(); status.set('Операция остановлена по тайм-ауту')
        root.after(40, tick)

    window_box.bind('<<ComboboxSelected>>', lambda _: (cancel(), start('inspect')))
    item_box.bind('<<ComboboxSelected>>', outline)
    for label, fn in [('Окна', lambda: start('windows')), ('Выполнить', lambda: start('action'))]:
        ttk.Button(bar,text=label,command=fn).pack(side='left')
    if server: ttk.Button(bar,text='Модель',command=lambda: start('plan')).pack(side='left')
    pause_button = ttk.Button(bar,text='Пауза',command=pause); pause_button.pack(side='left')
    ttk.Button(bar,text='Стоп',command=stop).pack(side='left')
    root.protocol('WM_DELETE_WINDOW', stop); root.after(0,tick); root.after(20,lambda: start('windows')); root.mainloop()

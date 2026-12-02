"""Local Windows UIA controller. The API has no route into this process."""
import ctypes
import multiprocessing as mp
import os
import time
from collections.abc import Callable
from functools import partial
from ctypes import wintypes
from .language import text as tr


def controls(hwnd, pid):
    from pywinauto import Desktop
    window = Desktop(backend='uia').window(handle=hwnd).wrapper_object()
    if window.process_id() != pid:
        raise ValueError(tr('Окно изменилось', 'Window changed'))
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
    payload: list | str
    try:
        from pywinauto import Desktop
        if op == 'windows':
            payload = [(w.handle, w.process_id(), w.window_text()[:100]) for w in Desktop(backend='uia').windows()
                       if w.window_text() and w.process_id() != args[0]]
        else:
            hwnd, pid = args[:2]
            if op in ('minimize','restore','maximize','close'):
                selected = Desktop(backend='uia').window(handle=hwnd).wrapper_object()
                if selected.process_id() != pid or selected.window_text()[:100] != args[2]:
                    raise ValueError(tr('Окно изменилось', 'Window changed'))
                pattern = selected.iface_window
                if op == 'close':
                    pattern.Close()  # Native close request; never force termination or confirm a save dialog.
                    payload = tr('Закрытие запрошено; проверьте диалог сохранения.', 'Close requested; check for a save dialog.')
                else:
                    state = {'restore':0, 'maximize':1, 'minimize':2}[op]
                    pattern.SetWindowVisualState(state)
                    deadline = time.monotonic() + 2
                    while pattern.CurrentWindowVisualState != state and time.monotonic() < deadline:
                        time.sleep(.025)
                    if pattern.CurrentWindowVisualState != state:
                        raise ValueError(tr('Состояние окна не подтверждено','Window state not verified'))
                    payload = tr('Состояние окна подтверждено','Window state verified')
                channel.send((True, payload)); return
            items = controls(hwnd, pid)
            if op in ('inspect','discover','pick-drop'):
                payload = [row[:4] for row in items]
            else:
                rid, kind, name, bounds = args[2]
                match = next((row for row in items if row[:3] == (rid, kind, name)), None)
                if not match:
                    raise ValueError(tr('Элемент изменился: обновите список', 'Control changed: refresh the list'))
                element = match[-1]
                if op == 'drag-to':
                    other = next((row for row in items if row[:3] == tuple(args[3][:3])), None)
                    if not other or other[:3] == match[:3]: raise ValueError(tr('Цель изменилась','Target changed'))
                    payload = drag_to(hwnd,pid,element,other[-1])
                elif op == 'invoke' and kind == 'Button':
                    element.iface_invoke.Invoke()
                    payload = tr('UIA Invoke выполнен. Проверьте новое состояние окна.', 'UIA Invoke complete. Verify the new window state.')
                elif op == 'fill' and kind == 'Edit':
                    element.iface_value.SetValue(args[3])
                    if element.iface_value.CurrentValue != args[3]:
                        raise ValueError(tr('Значение поля не подтверждено', 'Field value was not verified'))
                    payload = tr('Текст подтверждён чтением поля через UIA.', 'Text verified through UIA readback.')
                elif op in ('mouse', 'keyboard', 'double-click', 'right-click', 'drag', 'scroll-up', 'scroll-down','home','end','select-all'):
                    payload = native_input(hwnd, pid, element, kind, op, args[3])
                else:
                    raise ValueError(tr('Действие не соответствует типу элемента', 'Action does not match the control type'))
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
        raise ValueError(tr('У элемента нет отдельного HWND выбранного окна', 'Control has no separate HWND in the selected window'))
    def send(message, key, value=0):
        result = ctypes.c_size_t()
        if not user32.SendMessageTimeoutW(child, message, key, value, 2, 300, ctypes.byref(result)):
            raise ValueError(tr('Элемент не подтвердил обработку сообщения', 'Control did not acknowledge the message'))
    if op in ('double-click','right-click','drag','scroll-up','scroll-down'):
        rect = wintypes.RECT()
        if not user32.GetClientRect(child, ctypes.byref(rect)) or not (2 <= rect.right < 32768 and 2 <= rect.bottom < 32768):
            raise ValueError(tr('Некорректные границы элемента','Invalid control bounds'))
        x, y = rect.right // 2, rect.bottom // 2
        point = x | (y << 16)
        if op.startswith('scroll-'):
            screen = wintypes.POINT(x,y)
            if not user32.ClientToScreen(child,ctypes.byref(screen)) or not all(-32768 <= n < 32768 for n in (screen.x,screen.y)):
                raise ValueError(tr('Координаты вне диапазона','Coordinates out of range'))
            delta = 120 if op == 'scroll-up' else -120
            send(0x020A,(delta & 65535)<<16,(screen.x & 65535) | ((screen.y & 65535)<<16))
        elif op == 'right-click':
            send(0x0204,2,point); send(0x0205,0,point)
        elif op == 'double-click':
            send(0x0201,1,point); send(0x0202,0,point); send(0x0203,1,point); send(0x0202,0,point)
        else:
            start = (rect.right // 4) | (y << 16)
            end = (3 * rect.right // 4) | (y << 16)
            send(0x0201,1,start)
            try: send(0x0200,1,end)
            finally: send(0x0202,0,end)
        return tr('Жест передан; проверьте результат в выбранном окне.', 'Gesture sent; verify the result in the selected window.')
    if op == 'mouse' and kind == 'Button':
        rect = wintypes.RECT()
        if not user32.GetClientRect(child, ctypes.byref(rect)):
            raise ValueError(tr('Не удалось определить границы кнопки', 'Could not determine button bounds'))
        point = (rect.right // 2) | ((rect.bottom // 2) << 16)
        send(0x201, 1, point); send(0x202, 0, point)
        return tr('Нажатие передано выбранной кнопке.', 'Click delivered to the selected button.')
    if op in ('home','end','select-all') and kind == 'Edit':
        if op == 'select-all': send(0xB1,0,-1)
        else:
            key = 0x24 if op == 'home' else 0x23
            send(0x100,key); send(0x101,key)
        return tr('Команда поля передана','Edit command sent')
    if op == 'keyboard' and kind == 'Edit' and len(text) <= 256 and text.isprintable():
        # Send printable UTF-16 units only. Do not synthesize global shortcuts.
        send(0xB1, 0, -1)
        encoded = text.encode('utf-16le')
        for i in range(0, len(encoded), 2):
            send(0x102, int.from_bytes(encoded[i:i+2], 'little'))
        if element.iface_value.CurrentValue != text:
            raise ValueError(tr('Введённый текст не подтверждён чтением поля', 'Field readback did not match input'))
        return tr('Клавиатурный ввод подтверждён чтением поля.', 'Keyboard input verified by reading the field.')
    raise ValueError(tr('Требуется кнопка или обычное поле и 1–256 печатных символов', 'Select a button or a regular field and enter 1–256 printable characters'))


def drag_to(window, pid, source, target) -> str:
    """Send source-relative drag messages; never move the physical mouse or target another process."""
    user32 = ctypes.windll.user32
    centers = []
    for control in (source,target):
        child = control.handle
        owner = wintypes.DWORD(); rect = wintypes.RECT()
        user32.GetWindowThreadProcessId(child, ctypes.byref(owner))
        if not child or owner.value != pid or not user32.IsChild(window,child) or not user32.GetClientRect(child,ctypes.byref(rect)):
            raise ValueError('Invalid drag target')
        point = wintypes.POINT(rect.right//2,rect.bottom//2)
        if not user32.ClientToScreen(child,ctypes.byref(point)) or not user32.ScreenToClient(source.handle,ctypes.byref(point)):
            raise ValueError('Invalid drag coordinates')
        if not all(-32768 <= coord <= 32767 for coord in (point.x,point.y)): raise ValueError('Coordinates out of range')
        centers.append((point.x & 65535) | ((point.y & 65535)<<16))
    def send(message, key, point):
        result = ctypes.c_size_t()
        if not user32.SendMessageTimeoutW(source.handle,message,key,point,2,300,ctypes.byref(result)):
            raise ValueError('Control did not acknowledge drag')
    send(0x201,1,centers[0])
    try: send(0x200,1,centers[1])
    finally: send(0x202,0,centers[1])
    return tr('Жест передан; проверьте результат.', 'Gesture sent; verify result.')


def monitor_bounds() -> list[tuple[int,int,int,int]]:
    """Physical virtual-desktop coordinates, including negative monitor origins."""
    bounds: list[tuple[int,int,int,int]] = []
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                                  ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    @callback
    def collect(_monitor, _dc, region, _data):
        rect = region.contents
        bounds.append((rect.left,rect.top,rect.right,rect.bottom))
        return True
    if not ctypes.windll.user32.EnumDisplayMonitors(None,None,collect,0):
        raise OSError('EnumDisplayMonitors')
    return bounds


def propose(channel, server, token, goal, target, verified):
    import httpx
    from shared.computer import parser
    try:
        with httpx.Client(base_url=server, trust_env=False, timeout=30, headers={'Authorization': 'Bearer ' + token}) as client:
            response = client.post('/api/agent/computer', json={'goal': goal, 'target': {'kind': target[1], 'name': target[2]}, 'verified': verified})
            action = parser.validate_python(response.raise_for_status().json())
            expected = 'fill' if target[1] == 'Edit' else 'invoke'
            if action.tool != 'finish' and (verified or action.tool != expected):
                raise ValueError(tr('Действие не соответствует выбранной цели', 'Action does not match the selected target'))
            channel.send((True, action.model_dump()))
    except Exception as exc:
        channel.send((False, str(exc)))
    finally:
        channel.close()


def choose(channel, server, token, body):
    import httpx
    from shared.computer import DecideTurn, Select, decision_parser
    try:
        turn = DecideTurn.model_validate(body)
        with httpx.Client(base_url=server, trust_env=False, timeout=30, headers={'Authorization':'Bearer '+token}) as client:
            result = decision_parser.validate_python(client.post('/api/agent/computer/decide',json=body).raise_for_status().json())
            if isinstance(result,Select) and result.grant not in turn.remaining(): raise ValueError(tr('Цель не разрешена', 'Target not allowed'))
            channel.send((True,result.model_dump()))
    except Exception as exc: channel.send((False,str(exc)))
    finally: channel.close()


def panel(server=None, token=None, motion='full'):
    if os.name != 'nt':
        raise ValueError(tr('Для Computer Use требуется Windows', 'Computer Use requires Windows'))
    import tkinter as tk
    from tkinter import messagebox, ttk
    user32 = ctypes.windll.user32
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    root = tk.Tk()
    root.title('PrivateAI · Computer Use')
    root.configure(bg='#14161c', padx=16, pady=12)
    root.attributes('-topmost', True)
    root.resizable(False, False)
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.',background='#14161c',foreground='#f1f1f4',font=('Segoe UI',10))
    style.configure('TButton',padding=(10,7),background='#292c35',borderwidth=0)
    style.map('TButton',background=[('active','#51476b')])
    style.configure('TEntry',fieldbackground='#1b1d25',foreground='#f1f1f4',padding=5)
    style.map('TCombobox',fieldbackground=[('readonly','#1b1d25')],foreground=[('readonly','#f1f1f4')])
    style.configure('Danger.TButton',background='#82243a',foreground='white')
    style.configure('Activity.Horizontal.TProgressbar',troughcolor='#292c35',background='#a99af8',borderwidth=0,thickness=3)
    root.option_add('*TCombobox*Listbox.background','#1a2232')
    root.option_add('*TCombobox*Listbox.foreground','#f8fafc')
    if motion != 'disabled':
        root.attributes('-alpha',.5)
        for index in range(1,6):
            root.after(index*(32 if motion=='full' else 16),partial(root.attributes,'-alpha',.5+index*.1))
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
        raise ValueError(tr('Ctrl+Alt+F12 недоступна. Панель не запущена.', 'Ctrl+Alt+F12 unavailable. Panel not started.'))
    context = mp.get_context('spawn')
    process = receiver = None
    pending = ''
    started = time.monotonic()
    deadline = 0.0
    operations = 0
    paused = False
    plan = None
    sequence: list[tuple[tuple,tuple,str]] = []
    step_number = 0
    running_sequence = False
    objective = ''
    verified_order: list[int] = []
    selected_grant = 0
    windows: list[tuple[int,int,str]] = []
    items: list[tuple] = []
    previous_ids: set[tuple] = set()
    drag_source: tuple | None = None
    borders: list[tk.Toplevel] = []
    status = tk.StringVar(value=tr('Выберите одно окно', 'Select one window'))
    clock = tk.StringVar()
    sequence_status = tk.StringVar(value=tr('Маршрут пуст', 'No steps selected'))
    title = tk.Label(root, text='◈  PrivateAI   /   Computer Use', fg='#a99af8', bg='#14161c', font=('Segoe UI', 10, 'bold'))
    title.pack(anchor='w')
    progress = ttk.Progressbar(root,style='Activity.Horizontal.TProgressbar',mode='indeterminate',length=340)
    progress.pack(fill='x',pady=(4,8))
    was_active = False
    ttk.Label(root, textvariable=status, wraplength=360,font=('Segoe UI',11)).pack(fill='x', pady=(5,3))
    ttk.Label(root, textvariable=clock,foreground='#adb0bc').pack(fill='x',pady=(0,4))
    controls = ttk.Frame(root); controls.pack(fill='x',pady=(6,0))
    center = ttk.Frame(root)
    window_box = ttk.Combobox(center, state='readonly', width=48)
    item_box = ttk.Combobox(center, state='readonly', width=48)
    window_box.pack(fill='x', pady=4); item_box.pack(fill='x', pady=4)
    text = ttk.Entry(center)
    text.pack(fill='x')
    method = tk.BooleanVar(value=False)
    ttk.Checkbutton(center, text=tr('Адресные сообщения мыши / клавиатуры', 'Targeted mouse / keyboard messages'), variable=method).pack(anchor='w')
    bar = ttk.Frame(center); bar.pack(fill='x')

    def discard_sequence():
        nonlocal running_sequence, step_number, plan, objective
        objective = ''; verified_order.clear()
        running_sequence = False; step_number = 0; plan = None
        sequence.clear(); sequence_status.set(tr('Маршрут пуст', 'No steps selected'))

    def add_step():
        if process or paused or running_sequence: return
        i, j = window_box.current(), item_box.current()
        goal = text.get().strip()
        if i < 0 or j < 0 or not 1 <= len(goal) <= 256:
            status.set(tr('Выберите окно, элемент и введите задачу шага', 'Choose a window, a control and a task for this step')); return
        if len(sequence) >= 12:
            status.set(tr('Максимум 12 шагов', 'Maximum 12 steps')); return
        sequence.append((tuple(windows[i]), items[j], goal))
        sequence_status.set(tr('Выбрано шагов: ', 'Selected steps: ') + str(len(sequence)) + tr(' · последний: ', ' · last: ') + items[j][2])

    def launch_model(verified):
        nonlocal receiver, process, deadline, pending
        if not plan or stopped.is_set() or paused: return
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=propose, args=(sender,server,token,plan[2],plan[1],verified),daemon=True)
        pending = 'report' if verified else 'plan'
        status.set(tr('Проверка результата', 'Verify result') if verified else tr('Ожидание предложения модели', 'Waiting for model proposal'))
        deadline = time.monotonic()+35; process.start(); sender.close()

    def next_step():
        nonlocal receiver, process, pending, deadline
        if not running_sequence or paused or stopped.is_set(): return
        if objective:
            body = {'goal':objective,'grants':[{'kind':target[1],'name':target[2],'instruction':goal} for _,target,goal in sequence],
                    'verified_order':list(verified_order)}
            receiver,sender = context.Pipe(duplex=False)
            pending='choose'; deadline=time.monotonic()+35; status.set(tr('Планирование следующего действия', 'Planning the next action'))
            process=context.Process(target=choose,args=(sender,server,token,body),daemon=True); process.start(); sender.close()
            return
        if step_number == len(sequence):
            count = len(sequence); discard_sequence(); status.set(tr(f'Маршрут завершён: {count} шагов', f'Sequence complete: {count} steps')); return
        begin_grant(step_number+1)

    def begin_grant(index):
        nonlocal plan, step_number, selected_grant
        selected_grant = index
        window, target, goal = sequence[index-1]
        step_number += 1
        plan = (window[:2], target, goal)
        sequence_status.set(tr('Шаг ', 'Step ') + f'{step_number}/{len(sequence)} · {window[2]} · {target[2]}')
        launch_model(False)

    def run_sequence(dynamic=False):
        nonlocal running_sequence, objective
        if paused or process or not sequence or running_sequence: return
        goal = text.get().strip() if dynamic else ''
        if dynamic and not 1 <= len(goal) <= 512: status.set(tr('Введите общую цель', 'Enter the overall goal')); return
        summary = '\n'.join(f'{i}. {w[2]} · {t[1]} {t[2]}: {g}' for i,(w,t,g) in enumerate(sequence,1))
        mode = goal or tr('По порядку', 'In order')
        details = tr(f'Сервер: {server}\nЦель: {mode}\nПередаются тип, имя элемента и задача каждого шага.',
                     f'Server: {server}\nGoal: {mode}\nThe control type, name and task for each step will be sent.')
        if not messagebox.askyesno(tr('Разрешить маршрут?', 'Allow this sequence?'), details + '\n\n' + summary, parent=root): return
        objective = goal
        running_sequence = True; next_step()

    def clear_borders():
        while borders:
            borders.pop().destroy()

    def outline(_=None, *, color='#a99af8', target=None):
        clear_borders()
        index = item_box.current()
        if (index < 0 and target is None) or paused:
            return
        x, y, r, b = (items[index] if target is None else target)[3]
        for left, top, width, height in [(x,y,r-x,2),(x,b-2,r-x,2),(x,y,2,b-y),(r-2,y,2,b-y)]:
            if width <= 0 or height <= 0:
                continue
            strip = tk.Toplevel(root); strip.overrideredirect(True); strip.attributes('-topmost', True)
            strip.configure(bg=color); strip.geometry(f'{width}x{height}')
            strip.update_idletasks()
            handle = user32.GetParent(strip.winfo_id()) or strip.winfo_id()
            user32.SetWindowLongW(handle, -20, user32.GetWindowLongW(handle,-20) | 0x08080020)
            user32.SetWindowPos(handle,-1,left,top,width,height,0x0010)
            borders.append(strip)
        snapshot = list(borders)
        def fade(alpha):
            for strip in snapshot:
                if strip.winfo_exists(): strip.attributes('-alpha', alpha)
        if motion == 'full':
            for delay, alpha in [(200,.8),(400,.5),(600,.25)]:
                root.after(delay, partial(fade, alpha))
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
        discard_sequence()
        paused = not paused
        cancel(); status.set(tr('Пауза', 'Pause') if paused else tr('Готово', 'Ready')); pause_button.configure(text=tr('Продолжить', 'Resume') if paused else tr('Пауза', 'Pause'))

    def start(op):
        nonlocal process, receiver, pending, deadline, plan, drag_source
        if paused or process or stopped.is_set() or running_sequence:
            return
        target_worker: Callable[...,object] = worker
        args: list = []
        if op == 'windows':
            args = [os.getpid()]; items.clear(); item_box.set(''); item_box.configure(values=[])
        else:
            i = window_box.current()
            if i < 0: return
            args = list(windows[i][:2])
            if op in ('minimize','restore','maximize','close'):
                title = windows[i][2]
                if not messagebox.askyesno(tr('Разрешить действие?', 'Allow this action?'), f'{op} · {title} · PID {windows[i][1]}', parent=root): return
                if stopped.is_set() or paused: return
                args.append(title)
            elif op in ('inspect','discover','pick-drop'):
                if op == 'pick-drop':
                    j = item_box.current()
                    if j < 0: return
                    drag_source = items[j]
                previous_ids.clear(); previous_ids.update(row[0] for row in items)
                items.clear(); item_box.set(''); item_box.configure(values=[])
            else:
                j = item_box.current()
                if j < 0: return
                target = items[j]
                if op in ('plan', 'report'):
                    if op == 'plan':
                        goal = text.get().strip()
                        if not 1 <= len(goal) <= 256: status.set(tr('Введите задачу (1–256 символов)', 'Enter a task (1–256 characters)')); return
                        if not messagebox.askyesno(tr('Передать модели?', 'Send to model?'), f'{server}\n{target[1]}: {target[2]}\n' + tr('Задача: ', 'Task: ') + goal, parent=root): return
                        plan = (tuple(args), target, goal)
                    if not plan or plan[:2] != (tuple(args), target) or stopped.is_set(): return
                    args = [server, token, plan[2], target, op == 'report']; target_worker = propose
                else:
                    action = 'invoke' if target[1] == 'Button' else 'fill'
                    if op in ('double-click','right-click','drag','scroll-up','scroll-down','home','end','select-all'):
                        action = op
                        plan = None
                    elif op == 'suggested':
                        if not plan or plan[:2] != (tuple(args), target): return
                    else:
                        plan = None
                        if method.get(): action = 'mouse' if target[1] == 'Button' else 'keyboard'
                    detail = f'{action} · {windows[i][2]} · {target[1]} {target[2]}'
                    if action in ('fill', 'keyboard'): detail += tr('\nТекст: ', '\nText: ') + text.get()
                    if not messagebox.askyesno(tr('Разрешить действие?', 'Allow this action?'), detail, parent=root): plan = None; return
                    if paused or stopped.is_set() or not root.winfo_exists(): return
                    op = action; args.extend([target, text.get()]); outline(color='#a78bfa',target=target)
        pending = op; status.set(tr('Выполняется: ', 'Running: ') + op); deadline = time.monotonic() + 12
        receiver, sender = context.Pipe(duplex=False)
        process_args = (sender, op, args) if target_worker is worker else (sender, *args)
        process = context.Process(target=target_worker, args=process_args, daemon=True)
        process.start(); sender.close()

    def tick():
        nonlocal operations, plan, was_active
        if stopped.is_set():
            stop(); return
        active = process is not None
        if active != was_active:
            was_active = active
            if active and motion=='full': progress.start(45)
            else: progress.stop()
        clock.set(tr('Операций: ', 'Operations: ') + f'{operations}   ·   {int(time.monotonic()-started)}' + tr(' с   ·   Стоп: ', ' s   ·   Stop: ') + 'Ctrl+Alt+F12')
        if process and receiver is not None and receiver.poll():
            try: ok, data = receiver.recv()
            except EOFError: ok, data = False, tr('Процесс завершился без результата', 'Process exited without a result')
            cancel()
            if ok and pending == 'windows':
                windows[:] = data; window_box.set(''); window_box.configure(values=[f'{w[2]} · {w[1]}' for w in data]); status.set(tr('Выберите окно', 'Select a window'))
            elif ok and pending in ('inspect','discover','pick-drop'):
                items[:] = data; item_box.configure(values=[f'{i+1}. {v[1]} · {v[2]}' for i,v in enumerate(data)]); status.set(tr('Найдено элементов: ', 'Controls found: ') + str(len(data)))
                candidates = [(idx,row) for idx,row in enumerate(items) if (pending == 'discover' and row[0] not in previous_ids) or (pending == 'pick-drop' and drag_source and row[:3] != drag_source[:3])]
                if candidates: pick_target(candidates, pending == 'pick-drop')
            elif ok and pending == 'choose' and running_sequence:
                if data['tool'] == 'finish':
                    count=len(verified_order); report=data['report']; discard_sequence(); status.set(tr('Проверено: ', 'Verified: ') + f'{count}. {report}')
                elif 1 <= data['grant'] <= len(sequence) and data['grant'] not in verified_order: begin_grant(data['grant'])
                else: discard_sequence(); status.set(tr('Не разрешён выбор цели', 'Target selection not allowed'))
            elif ok and pending in ('plan', 'report'):
                if running_sequence:
                    if pending == 'report' and data['tool'] == 'finish':
                        verified_order.append(selected_grant); status.set(data['report']); next_step()
                    elif data['tool'] == 'finish':
                        discard_sequence(); status.set(tr('Модель не предложила действие: ', 'No action proposed: ')+data['report'])
                    else:
                        run_proposal(data)
                elif data['tool'] == 'finish': status.set(data['report']); plan = None
                elif plan:
                    if data['tool'] == 'fill': text.delete(0,'end'); text.insert(0,data['text'])
                    start('suggested')
            else:
                operations += int(ok); status.set(str(data)[:200])
                if ok and pending in ('mouse','invoke','double-click','right-click','drag','scroll-up','scroll-down'):
                    outline(color='#34d399',target=plan[1] if plan else None)
                if ok and running_sequence:
                    if pending == 'invoke' and not messagebox.askyesno(tr('Проверка результата', 'Verify result'), tr('Наблюдаемый результат соответствует задаче шага?', 'Does the observed result match the step objective?'), parent=root):
                        discard_sequence(); status.set(tr('Остановлено: эффект кнопки не подтверждён', 'Stopped: button effect was not verified'))
                    else: launch_model(True)
                elif running_sequence:
                    discard_sequence(); status.set(tr('Маршрут остановлен: ', 'Sequence stopped: ')+str(data)[:150])
                elif ok and plan and pending == 'fill': start('report')
                elif ok and plan and pending == 'invoke':
                    if messagebox.askyesno(tr('Проверка результата', 'Verify result'), tr('Целевое окно достигло ожидаемого состояния?', 'Has the target window reached the expected state?'), parent=root): start('report')
                    else: plan = None
                else: plan = None
        elif process and time.monotonic() > deadline:
            cancel(); discard_sequence(); status.set(tr('Операция остановлена по тайм-ауту', 'Operation stopped after timeout'))
        root.after(40, tick)

    def pick_target(candidates, dragging):
        from tkinter import simpledialog
        nonlocal process, receiver, pending, deadline
        listing = '\n'.join(f'{index+1}. {row[1]} · {row[2]}' for index,row in candidates)
        choice = simpledialog.askinteger(tr('Выбор цели','Select target'),listing,parent=root,minvalue=1,maxvalue=len(items))
        target = next((row for index,row in candidates if index+1 == choice), None)
        if choice is None or not target or paused or stopped.is_set(): return
        item_box.current(choice-1); outline(target=target)
        if dragging and drag_source:
            window = windows[window_box.current()]
            if not messagebox.askyesno(tr('Перетащить?', 'Drag?'),f'{window[2]} · {drag_source[2]} → {target[2]}',parent=root): return
            if paused or stopped.is_set(): return
            receiver,sender = context.Pipe(duplex=False)
            process = context.Process(target=worker,args=(sender,'drag-to',[*window[:2],drag_source,target]),daemon=True)
            pending='drag-to'; deadline=time.monotonic()+12; process.start(); sender.close()

    def run_proposal(data):
        nonlocal process, receiver, pending, deadline
        window, target, goal = sequence[selected_grant-1]
        op = data['tool']; value = data.get('text','')
        detail = f'{window[2]} · {target[1]} {target[2]}\n' + tr('Задача: ', 'Task: ') + f'{goal}\n{op}: {value}'
        if not messagebox.askyesno(tr('Разрешить действие?', 'Allow this action?'),detail,parent=root):
            discard_sequence(); status.set(tr('Маршрут отменён', 'Sequence cancelled')); return
        if stopped.is_set() or paused or not running_sequence: return
        outline(color='#a78bfa',target=target)
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=worker,args=(sender,op,[*window[:2],target,value]),daemon=True)
        pending = op; deadline = time.monotonic()+12; status.set(tr('Выполняется: ', 'Running: ')+op)
        process.start(); sender.close()

    def change_window(_):
        cancel()
        if running_sequence: discard_sequence()
        start('inspect')

    window_box.bind('<<ComboboxSelected>>', change_window)
    window_menu = ttk.Menubutton(bar,text=tr('Окно','Window'))
    menu = tk.Menu(window_menu,tearoff=False); window_menu.configure(menu=menu)
    def show_monitors():
        try:
            lines = [f'{i}: {r-l} × {b-t} · ({l}, {t})' for i,(l,t,r,b) in enumerate(monitor_bounds(),1)]
            messagebox.showinfo(tr('Мониторы','Displays'), '\n'.join(lines),parent=root)
        except OSError as exc: status.set(str(exc))
    menu.add_command(label=tr('Мониторы','Displays'),command=show_monitors)
    def open_notepad():
        import subprocess
        if not stopped.is_set() and not paused and messagebox.askyesno(tr('Открыть Блокнот?', 'Open Notepad?'), 'Windows Notepad',parent=root):
            if not stopped.is_set():
                subprocess.Popen([os.path.join(os.environ['SystemRoot'],'System32','notepad.exe')])
    menu.add_command(label=tr('Запустить Блокнот','Launch Notepad'),command=open_notepad)
    menu.add_command(label=tr('Найти новые элементы','Discover new controls'),command=partial(start,'discover'))
    for op, label in [('minimize',tr('Свернуть','Minimize')),('maximize',tr('Развернуть','Maximize')),
                      ('restore',tr('Восстановить','Restore')),('close',tr('Запросить закрытие','Request close'))]:
        menu.add_command(label=label,command=partial(start,op))
    window_menu.pack(side='left')
    gestures = ttk.Menubutton(bar,text=tr('Жест','Gesture'))
    gesture_menu = tk.Menu(gestures,tearoff=False); gestures.configure(menu=gesture_menu)
    for op, label in [('double-click',tr('Двойное нажатие','Double click')),('right-click',tr('Правое нажатие','Right click')),
                      ('drag',tr('Перетащить внутри элемента','Drag within control')),('scroll-up',tr('Прокрутить вверх','Scroll up')),
                      ('scroll-down',tr('Прокрутить вниз','Scroll down'))]:
        gesture_menu.add_command(label=label,command=partial(start,op))
    gestures.pack(side='left')
    gesture_menu.add_command(label=tr('Перетащить к элементу…','Drag to control…'),command=partial(start,'pick-drop'))
    for op,label in [('home','Home'),('end','End'),('select-all',tr('Выделить весь текст','Select all text'))]:
        gesture_menu.add_command(label=label,command=partial(start,op))
    item_box.bind('<<ComboboxSelected>>', outline)
    for label, fn in [(tr('Окна', 'Windows'), lambda: start('windows')), (tr('Выполнить', 'Run'), lambda: start('action'))]:
        ttk.Button(bar,text=label,command=fn).pack(side='left')
    if server: ttk.Button(bar,text=tr('Модель', 'Model'),command=lambda: start('plan')).pack(side='left')
    def toggle_center():
        if center.winfo_manager():
            center.pack_forget(); expand.configure(text=tr('Управление','Controls')); expand.focus_set()
        else:
            center.pack(fill='x',pady=(12,0)); expand.configure(text=tr('Свернуть','Compact')); window_box.focus_set()
    expand = ttk.Button(controls,text=tr('Управление','Controls'),command=toggle_center); expand.pack(side='left')
    pause_button = ttk.Button(controls,text=tr('Пауза', 'Pause'),command=pause); pause_button.pack(side='left',padx=5)
    ttk.Button(controls,text=tr('Стоп', 'Stop'),style='Danger.TButton',command=stop).pack(side='right')
    if server:
        route_bar = ttk.Frame(center); route_bar.pack(fill='x',pady=4)
        ttk.Button(route_bar,text=tr('+ Шаг', 'Add step'),command=add_step).pack(side='left')
        ttk.Button(route_bar,text=tr('Запустить маршрут', 'Run sequence'),command=run_sequence).pack(side='left')
        ttk.Button(route_bar,text=tr('По цели', 'By goal'),command=lambda: run_sequence(True)).pack(side='left')
        ttk.Button(route_bar,text=tr('Сброс', 'Reset'),command=lambda: (cancel(),discard_sequence())).pack(side='left')
        ttk.Label(center,textvariable=sequence_status).pack(fill='x')
    root.protocol('WM_DELETE_WINDOW', stop); root.after(0,tick); root.after(20,lambda: start('windows')); root.mainloop()

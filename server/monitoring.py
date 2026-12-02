import csv
import io
import shutil
import subprocess
import threading
import time
import os
from collections import deque
from pathlib import Path

import psutil

from fastapi import APIRouter

from .access import Token, administrator
from .store import database

router = APIRouter()
_lock = threading.Lock()
_cached = None
_until = 0.0
_system_lock = threading.Lock()
_samples = deque(maxlen=120)
_last_sample = 0.0


def sample_gpu():
    executable = shutil.which('nvidia-smi')
    if executable:
        try:
            result = subprocess.run([executable, '--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total',
                                     '--format=csv,noheader,nounits'], timeout=3, check=True, capture_output=True, text=True)
            rows = []
            for name, temp, load, used, total in csv.reader(io.StringIO(result.stdout), skipinitialspace=True):
                def number(value):
                    return int(value) if value.strip().isdigit() else None
                rows.append({'name': name, 'temperature_c': number(temp), 'utilization_pct': number(load),
                             'memory_used_mib': number(used), 'memory_total_mib': number(total)})
            if rows:
                return {'available': True, 'sampled_at': int(time.time()), 'gpus': rows}
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return {'available': False, 'sampled_at': int(time.time()), 'gpus': []}


@router.get('/api/admin/gpu')
def gpu(token: Token):
    with database() as db:
        administrator(db, token)
    global _cached, _until
    with _lock:
        if _cached is None or time.monotonic() >= _until:
            _cached = sample_gpu()
            _until = time.monotonic() + 5
        return _cached


@router.get('/api/admin/system')
def system_samples(token: Token):
    with database() as db:
        administrator(db, token)
    global _last_sample
    with _system_lock:
        if not _samples or time.monotonic() - _last_sample >= 5:
            volume = Path(os.getenv('PRIVATEAI_DB', 'privateai.sqlite3')).resolve().parent
            disk = shutil.disk_usage(volume)
            ram = psutil.virtual_memory()
            _samples.append({'time': int(time.time()), 'cpu': psutil.cpu_percent(interval=.1),
                             'ram': ram.percent, 'ram_available': ram.available, 'ram_total': ram.total,
                             'disk_free': disk.free, 'disk_total': disk.total})
            _last_sample = time.monotonic()
        return {'samples': list(_samples)}

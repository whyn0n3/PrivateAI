import csv
import io
import shutil
import subprocess
import threading
import time

from fastapi import APIRouter

from .access import Token, administrator
from .store import database

router = APIRouter()
_lock = threading.Lock()
_cached = None
_until = 0.0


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

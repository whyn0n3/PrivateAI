"""Compare JSONL benchmark runs; keep mocks separate from measured inference."""
import argparse
import json
from pathlib import Path


def report(paths):
    rows = []
    for path in paths:
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            if line.strip():
                row = json.loads(line)
                rows.append((row.get('label') or path.stem,row))
    print('| Режим | Конфигурация | Клиенты | Успех | TTFT, с | Всего, с | Очередь, мс |')
    print('|---|---|---:|---:|---:|---:|---:|')
    for label,r in sorted(rows,key=lambda item:(item[1]['inference'],item[1]['clients'],item[0])):
        metrics = ['—' if r.get(k) is None else f'{r[k]:.3f}' for k in ('mean_ttft_s','mean_total_s','mean_queue_ms')]
        print(' | '.join([r['inference'],label.replace('|','/'),str(r['clients']),f"{r['success']}/{r['attempts']}",*metrics]))


if __name__ == '__main__':
    p=argparse.ArgumentParser(description='Сравнить реальные результаты benchmarks.load')
    p.add_argument('files',nargs='+',type=Path)
    report(p.parse_args().files)

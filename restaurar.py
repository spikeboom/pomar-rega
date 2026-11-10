#!/usr/bin/env python3
"""Restaura um backup SQL com o servidor parado, preservando o banco anterior."""
import argparse
from contextlib import closing
from datetime import datetime
from pathlib import Path
import shutil
import sqlite3
import tempfile

ROOT = Path(__file__).resolve().parent


def restore(source):
    data = ROOT / 'data'
    data.mkdir(exist_ok=True)
    target = data / 'pomar.sqlite3'
    with tempfile.TemporaryDirectory(dir=data) as temporary:
        candidate = Path(temporary) / 'restaurado.sqlite3'
        with closing(sqlite3.connect(candidate)) as db:
            db.executescript(source.read_text(encoding='utf-8'))
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Banco inválido.')
            if not db.execute('SELECT flow_lpm, rain_efficiency, calibrated FROM settings WHERE id=1').fetchone():
                raise ValueError('Configurações ausentes no backup.')
            db.execute('SELECT name, volume_l, interval_days, area_m2 FROM plants')
            db.execute('SELECT date, kind, plant_id, amount FROM events')
            if db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Referências inválidas no banco.')
            if db.execute('SELECT COUNT(*) FROM plants').fetchone()[0] != 4:
                raise ValueError('O backup precisa conter as quatro plantas.')
        if target.exists():
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
            backup = data / f'antes-restauracao-{stamp}.sqlite3'
            shutil.copy2(target, backup)
            print(f'Banco anterior preservado em: {backup}')
        candidate.replace(target)
    print('Backup restaurado. Inicie o aplicativo normalmente.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup', type=Path)
    args = parser.parse_args()
    restore(args.backup)

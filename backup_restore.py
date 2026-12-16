#!/usr/bin/env python3
"""AYNOVA QORE SQLite backup and restore utility (V27)."""
from __future__ import annotations
import argparse
import datetime as dt
import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'aynova.db'
BACKUP_DIR = ROOT / 'backups'

def connect(path: Path):
    return sqlite3.connect(str(path))

def integrity(path: Path) -> tuple[bool, str]:
    if not path.is_file():
        return False, 'File not found'
    try:
        with connect(path) as con:
            row = con.execute('PRAGMA integrity_check').fetchone()
        result = str(row[0]) if row else 'No integrity result'
        return result.lower() == 'ok', result
    except sqlite3.Error as exc:
        return False, str(exc)

def backup() -> Path:
    if not DB.exists():
        raise FileNotFoundError(f'Database not found: {DB}')
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    target = BACKUP_DIR / f'aynova_{stamp}.db'
    # SQLite backup API safely captures a consistent snapshot, including WAL data.
    src = connect(DB)
    dst = connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    ok, message = integrity(target)
    if not ok:
        target.unlink(missing_ok=True)
        raise RuntimeError(f'Backup integrity check failed: {message}')
    return target

def list_backups() -> list[Path]:
    if not BACKUP_DIR.exists():
        return []
    return sorted(BACKUP_DIR.glob('aynova_*.db'), key=lambda p: p.stat().st_mtime, reverse=True)

def restore(source: Path) -> None:
    source = source.resolve()
    ok, message = integrity(source)
    if not ok:
        raise RuntimeError(f'Restore rejected; backup failed integrity check: {message}')
    if source == DB.resolve():
        raise ValueError('Source is already the live database.')
    # Preserve the current live DB before replacing it.
    if DB.exists():
        backup()
    temp = DB.with_suffix('.restore.tmp')
    shutil.copy2(source, temp)
    ok, message = integrity(temp)
    if not ok:
        temp.unlink(missing_ok=True)
        raise RuntimeError(f'Restored copy failed integrity check: {message}')
    os.replace(temp, DB)

def main() -> int:
    parser = argparse.ArgumentParser(description='AYNOVA QORE database backup and restore')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('backup', help='Create and verify a timestamped database backup')
    sub.add_parser('list', help='List available backups')
    check = sub.add_parser('check', help='Check database integrity')
    check.add_argument('file', nargs='?', default=str(DB))
    restore_cmd = sub.add_parser('restore', help='Restore a verified backup (creates safety backup first)')
    restore_cmd.add_argument('file', help='Path to backup database')
    args = parser.parse_args()
    try:
        if args.command == 'backup':
            print(f'BACKUP OK: {backup()}')
        elif args.command == 'list':
            items = list_backups()
            if not items: print('No backups found.')
            for item in items: print(item)
        elif args.command == 'check':
            ok, message = integrity(Path(args.file))
            print(f"{'INTEGRITY OK' if ok else 'INTEGRITY FAILED'}: {message}")
            return 0 if ok else 2
        elif args.command == 'restore':
            source = Path(args.file)
            answer = input(f'Restore {source} over the live database? Type RESTORE to continue: ').strip()
            if answer != 'RESTORE':
                print('Restore cancelled.'); return 1
            restore(source)
            print('RESTORE OK. Restart AYNOVA QORE before using it.')
        return 0
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 2

if __name__ == '__main__':
    raise SystemExit(main())

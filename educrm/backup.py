"""Encrypted backups. A copied backup file is unreadable without the office key."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
import struct
import tempfile
import time
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .vault import Vault, VaultError

HEADER = b"EDUCRM-BACKUP-1\n"
PIECE = 1 << 20
ERASED = "erased.list"  # record numbers only, kept beside the key and beside the backups


def patiently(work, *args, seconds: float = 4.0):
    """Windows will not move or delete a file while a virus scanner reads it. Give the scanner a moment."""
    until = time.monotonic() + seconds
    while True:
        try:
            return work(*args)
        except PermissionError:
            if time.monotonic() > until:
                raise
            time.sleep(0.1)


def backup(system, folder: Path) -> Path:
    """Copy the live database without stopping work, then encrypt the copy."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"educrm-{time.strftime('%Y%m%d-%H%M%S')}.backup"
    handle, plain = tempfile.mkstemp(dir=system.settings.data_dir, suffix=".tmp")
    os.close(handle)
    try:
        copy = sqlite3.connect(plain)
        with copy:
            system.db._connection().backup(copy)
        copy.close()
        cipher, salt = AESGCM(system.vault.backup_key), secrets.token_bytes(8)
        with open(plain, "rb") as source, open(target, "wb") as out:
            out.write(HEADER + salt)
            number, piece = 0, source.read(PIECE)
            while True:
                following = source.read(PIECE)
                last = b"last" if not following else b"more"  # so a cut-off file is noticed
                sealed = cipher.encrypt(salt + struct.pack(">I", number), piece, last)
                out.write(struct.pack(">I", len(sealed)) + sealed)
                if not following:
                    break
                number, piece = number + 1, following
    finally:
        patiently(os.unlink, plain)
    system.log.write("backup.made", file=target.name)
    return target


def tidy(folder: Path, days: int = 14, months: int = 12) -> None:
    """Keep the latest backup of each of the last 14 days, and of each of the last 12 months."""
    by_day, by_month = {}, {}
    for file in sorted(folder.glob("educrm-????????-??????.backup"), reverse=True):  # the names sort by date
        by_day.setdefault(file.name[7:15], file)
        by_month.setdefault(file.name[7:13], file)
    keep = {*list(by_day.values())[:days], *list(by_month.values())[:months]}
    for file in folder.glob("educrm-????????-??????.backup"):
        if file not in keep:
            patiently(file.unlink)


def _line(vault: Vault, student_id: int, created_at: int) -> str:
    text = f"{student_id}:{created_at}"
    return f"{text}:{hmac.new(vault.log_key, f'erased:{text}'.encode(), hashlib.sha256).hexdigest()[:32]}"


def note_erased(settings, vault: Vault, student_id: int, created_at: int) -> None:
    """Remember that this record was erased, so that restoring an older backup erases it again."""
    kept = settings.data_dir / "keys" / ERASED
    kept.parent.mkdir(parents=True, exist_ok=True)
    with open(kept, "a", encoding="ascii") as f:
        f.write(_line(vault, student_id, created_at) + "\n")
    try:
        share_erased(settings, backup_folder(settings))
    except OSError:
        pass  # the drive is not connected; the next backup copies the list


def backup_folder(settings) -> Path:
    return Path(settings.backup_dir or settings.data_dir / "backups")


def share_erased(settings, folder: Path) -> None:
    kept = settings.data_dir / "keys" / ERASED
    if kept.exists():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ERASED).write_bytes(kept.read_bytes())


def erase_again(system, *lists: Path) -> int:
    """After a restore, erase whoever had been erased since that backup was made."""
    done = 0
    for line in {line for file in lists if file.exists() for line in file.read_text(encoding="ascii", errors="ignore").split()}:
        parts = line.split(":")
        if len(parts) != 3 or not (parts[0].isdigit() and parts[1].isdigit()) or not hmac.compare_digest(line, _line(system.vault, int(parts[0]), int(parts[1]))):
            continue
        if system.db.one("SELECT 1 FROM students WHERE id=? AND created_at=? AND erased_at IS NULL", int(parts[0]), int(parts[1])):
            system.leads.erase(int(parts[0]))
            done += 1
    return done


def restore(file: Path, vault: Vault, target: Path) -> Path:
    """Decrypt a backup into a database file. Refuses anything altered or cut short."""
    cipher = AESGCM(vault.backup_key)
    partial = target.with_suffix(".partial")
    try:
        with open(file, "rb") as source, open(partial, "wb") as out:
            if source.read(len(HEADER)) != HEADER:
                raise VaultError("This is not an EduCRM backup")
            salt, number, finished = source.read(8), 0, False
            while not finished:
                size = source.read(4)
                if len(size) != 4:
                    raise VaultError("This backup is cut short")
                sealed, nonce = source.read(struct.unpack(">I", size)[0]), salt + struct.pack(">I", number)
                try:
                    out.write(cipher.decrypt(nonce, sealed, b"more"))
                except InvalidTag:
                    try:
                        out.write(cipher.decrypt(nonce, sealed, b"last"))
                        finished = True
                    except InvalidTag:
                        raise VaultError("This backup was altered, or belongs to another office key") from None
                number += 1
        patiently(os.replace, partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return target

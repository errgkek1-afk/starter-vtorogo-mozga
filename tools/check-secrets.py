#!/usr/bin/env python3
"""Локальная проверка. 0 - нет совпадений, 1 - подозрение, 2 - неполная проверка."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

LIMIT = 16 * 1024 * 1024
PATTERNS = {
    "приватный ключ": r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    "ключ сервиса": r"(?:sk-[\w-]{16,}|gh[pousr]_[\w]{20,}|github_pat_\w{20,}|xox[abprs]-[\w-]{10,}|AIza[\w-]{30,}|(?:AKIA|ASIA)[A-Z0-9]{16})",
    "токен бота": r"\b\d{8,12}:[A-Za-z0-9_-]{30,}",
    "пароль в адресе": r"\b[a-zA-Z][a-zA-Z0-9+.-]{0,25}://[^\s/:@]+:[^\s/@]+@",
    "авторизация": r"(?i)\bbearer\s+[\w.~-]{12,}",
    "значение секрета": r"""(?i)(?:password|passwd|пароль|api[-_ ]?key|secret|token|токен|access[-_]?key)["']?\s*[:=]\s*["']?(?!\$|<|\{)[^\s"',;#}]{6,}""",
}
RULES = [(label, re.compile(pattern)) for label, pattern in PATTERNS.items()]


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args],
                                   stderr=subprocess.DEVNULL)


def staged():
    if git("rev-parse", "--show-prefix").strip():
        raise ValueError("Нужен корень репозитория")
    index = git("ls-files", "--stage", "-z")
    with subprocess.Popen(["git", "--no-replace-objects", "cat-file", "--batch"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as proc:
        for row in index.split(b"\0"):
            if not row:
                continue
            meta, path = row.split(b"\t", 1)
            mode, oid, stage = meta.split()
            name = os.fsdecode(path)
            if stage != b"0" or mode not in (b"100644", b"100755", b"120000"):
                yield name, None
                continue
            proc.stdin.write(oid + b"\n")
            proc.stdin.flush()
            obj, kind, size = proc.stdout.readline().split()
            if obj != oid or kind != b"blob":
                raise ValueError("Нет данных Git")
            size = int(size)
            if size > LIMIT:
                remaining = size
                while remaining:
                    chunk = proc.stdout.read(min(remaining, 65536))
                    if not chunk:
                        raise ValueError("Чтение прервано")
                    remaining -= len(chunk)
                data = None
            else:
                data = proc.stdout.read(size)
            if proc.stdout.read(1) != b"\n":
                raise ValueError("Чтение прервано")
            yield name, data
        proc.stdin.close()
        if proc.wait():
            raise ValueError("Ошибка Git")
    if git("ls-files", "--stage", "-z") != index:
        raise ValueError("Индекс изменился")


def tree(folder=Path(".")):
    for p in sorted(folder.iterdir()):
        if p.name == ".git":
            continue
        if p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()):
            link = os.readlink(p)
            if p.name == "CLAUDE.md" and link == "AGENTS.md" and p.is_file() and not p.with_name(link).is_symlink():
                yield str(p), os.fsencode(link)
            else:
                yield str(p), None
        elif p.is_dir():
            yield from tree(p)
        elif p.is_file() and p.stat().st_size <= LIMIT:
            yield str(p), p.read_bytes()
        else:
            yield str(p), None


def report(name, reason):
    print(json.dumps(name, ensure_ascii=False), "-", reason)


def scan(items):
    checked = hits = skipped = 0
    for name, data in items:
        if data is None:
            report(name, "пропуск: размер, ссылка, конфликт или особый тип")
            skipped += 1
            continue
        checked += 1
        base = Path(name).name.lower()
        if (base in {".env", "id_rsa", "id_ed25519", "credentials.json"}
                or base.endswith((".p12", ".pfx", ".key"))
                or (base.startswith(".env.") and base not in {".env.example", ".env.sample", ".env.template"})):
            report(name, "проверь назначение файла")
            hits += 1
        text = data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            for label, pattern in RULES:
                if pattern.search(line):
                    report(name, f"строка {number}, {label}")
                    hits += 1
                    break
    print(f"Проверено файлов {checked}, подозрений {hits}, пропусков {skipped}")
    return 2 if skipped else int(bool(hits))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, epilog="Лимит 16 МиБ на файл. Архивы не распаковываются.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tree", action="store_true", help="папка на диске, кроме .git")
    mode.add_argument("--staged", action="store_true", help="весь снимок Git для коммита")
    try:
        sys.exit(scan(staged() if parser.parse_args().staged else tree()))
    except (OSError, ValueError, subprocess.CalledProcessError):
        print("Проверка неполная. Проверь доступ к файлам и запуск из корня проекта.")
        sys.exit(2)

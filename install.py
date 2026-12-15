"""Установка из проверенного архива в текущий проект. Без --apply только просмотр."""
import argparse
import hashlib
import json
from pathlib import Path
import tarfile
import tempfile

NAME = "starter-vtorogo-mozga"
OLD = {
    "ebe377a6aa2959b5595e45fe392ed234dbbf6a098028230dc4fce1d3fadc9007",
    "33c301aca3083efd8581a8a46ead7591a6b7da9b822682c3a22f6620aeafdcac",
    "aea5fc68410c5afca673e0c6f58c4c02d551e4fcd84b252b71456db238123c9c",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(files):
    meta = json.loads(files["file-manifest.json"])
    actual = {k: {"bytes": len(v), "sha256": digest(v)}
              for k, v in files.items() if k != "file-manifest.json"}
    if meta["name"] != NAME or actual != meta["files"] or "SKILL.md" not in actual:
        raise SystemExit("Состав или содержимое отличается от манифеста.")
    return meta["version"]


def read_package(path, expected):
    files = {}
    with path.open("rb") as stream:
        if digest(stream.read()) != expected:
            raise SystemExit("SHA256 архива не совпадает.")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:gz") as archive:
            for entry in archive:
                prefix, _, key = entry.name.partition("/")
                if (prefix != NAME or not entry.isfile() or key in files
                        or any(part in ("", ".", "..") for part in key.split("/"))
                        or "\\" in key or ":" in key):
                    raise SystemExit("Недопустимый путь, тип файла или повтор в архиве.")
                files[key] = archive.extractfile(entry).read()
    if check(files) != "1.3.0":
        raise SystemExit("Нужен архив версии 1.3.0.")
    return files


def inspect(target, files):
    if not target.exists():
        return "Установка"
    conflict = "В папке свои файлы или изменения. Оставляю всё на месте."
    if not target.is_dir():
        raise SystemExit(conflict)
    old = {}
    dirs = set()
    for item in target.rglob("*"):
        key = item.relative_to(target).as_posix()
        if item.is_symlink() or key not in files and not item.is_dir():
            raise SystemExit(conflict)
        if item.is_dir():
            dirs.add(key)
        elif item.is_file():
            old[key] = item.read_bytes()
        else:
            raise SystemExit(conflict)
    if dirs != {str(Path(key).parent) for key in old if "/" in key}:
        raise SystemExit(conflict)
    if old == files:
        return None
    if digest(old.get("file-manifest.json", b"")) not in OLD:
        raise SystemExit(conflict)
    check(old)
    return "Обновление"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("--claude", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    files = read_package(args.archive, args.sha256)
    target = Path(".claude/skills" if args.claude else ".") / NAME
    for path in [*reversed(target.parents), target]:
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise SystemExit(f"Ссылка в пути установки: {path}")
    action = inspect(target, files)
    if not action:
        print(f"Уже установлен без изменений: {target}/SKILL.md")
        return
    print(f"{action}: {target}")
    if not args.apply:
        print("Только просмотр. Для записи добавь --apply.")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / NAME
        for key, data in files.items():
            out = stage / key
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as stream:
                stream.write(data)
        backup = None
        if inspect(target, files) != action:
            raise SystemExit("Состояние папки изменилось. Повтори проверку.")
        if target.exists():
            backup = Path(tempfile.mkdtemp(prefix=".starter-backup-", dir=".")) / NAME
            target.rename(backup)
            print(f"Прежняя версия сохранена: {backup}")
        try:
            stage.rename(target)
        except OSError:
            if backup and not target.exists():
                backup.rename(target)
            raise
    print(f"Открой {target}/SKILL.md с шага 0.")


if __name__ == "__main__":
    main()

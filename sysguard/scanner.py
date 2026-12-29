"""Проверка по запросу: слабые места системы и вирусы (через ClamAV). Только сообщает."""

import contextlib
import hashlib
import heapq
import json
import os
import queue
import re
import shutil
import socket
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from . import network

TEMP = ("/tmp/", "/var/tmp/", "/dev/shm/")
CLAM_DB = Path("/var/lib/clamav")
CLAMD = "clamd"                 # одни базы на все потоки, поэтому намного быстрее clamscan
CLAM_MEMORY = 2 * 1024 ** 3     # с запасом на один процесс clamscan
MAX_WORKERS = 4
QUICK_SIZE = 25 * 1024 ** 2
FULL_SIZE = 100 * 1024 ** 2     # больше clamscan по умолчанию не берёт
QUICK_TRUST = 7 * 86400
QUICK_TIME = 290                # секунд на вирусы, остаток проверится в следующий раз
MEDIA = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tga", ".dds", ".mp3", ".ogg", ".wav",
         ".flac", ".m4a", ".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".ttf", ".ttc", ".otf",
         ".ress", ".resource", ".assets", ".bundle", ".pak", ".bank", ".wem", ".iwd", ".ff")
STARTUP = ["~/.bashrc", "~/.bash_profile", "~/.profile", "~/.config/autostart",
           "~/.config/systemd/user", "/etc/profile.d", "/etc/cron.d", "/etc/crontab",
           "/etc/cron.daily", "/etc/cron.hourly", "/etc/systemd/system", "/etc/xdg/autostart"]
SUSPICIOUS = (
    (re.compile(r"\b(?:curl|wget)\b[^\n|;]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b"),
     "скачивает и сразу запускает код"),
    (re.compile(r"\bbase64\s+(?:-d|--decode)\b[^\n;]*\|\s*(?:ba|z|da)?sh\b"),
     "запускает закодированный код"),
    (re.compile(r"/dev/(?:tcp|udp)/"), "открывает скрытое сетевое соединение"),
    (re.compile(r"\b(?:nc|ncat)\b[^\n]*\s-(?:e|c)\s"), "отдаёт командную строку в сеть"),
    (re.compile(r"^\s*Exec\w*=\S*?(?:/tmp/|/var/tmp/|/dev/shm/)", re.M),
     "запускает программу из временной папки"),
    (re.compile(r"^\s*(?:export\s+)?LD_PRELOAD=\S", re.M), "внедряет библиотеку во все программы"),
)


@dataclass
class Finding:
    level: str   # info, warn, critical
    title: str
    advice: str = ""
    path: str = ""
    threat: str = ""   # имя вируса, если это находка ClamAV


class Cancelled(Exception):
    pass


class Scanner:
    def __init__(self, targets: list[str], progress=lambda text, detail="": None,
                 quick: bool = False, cache_path=None, ignored=(), skip=None, amount=lambda *numbers: None):
        self.targets = targets
        self.progress = progress
        self.cancelled = threading.Event()
        self.quick = quick
        self.skip = str(skip) if skip else None  # папка карантина
        self.amount = amount  # (процент, проверено, всего)
        self.ignored = {(item["threat"], item["sha256"]) for item in ignored}
        self.cache_path = cache_path
        self.processes = set()
        self.expired = threading.Event()
        self.remaining = 0  # файлов не успели проверить
        self.checked = self.skipped = 0

    def expire(self):
        """Время быстрой проверки вышло: останавливает только поиск вирусов."""
        self.expired.set()
        self.terminate("clamscan", CLAMD)

    def cancel(self):
        self.cancelled.set()
        self.terminate()

    def terminate(self, *names):
        for process in list(self.processes):
            if process.poll() is None and (not names or any(n in process.args for n in names)):
                process.kill()  # временные файлы лежат в нашей папке и удалятся с ней

    def run(self):
        """Отдаёт находки по мере появления."""
        for title, check in (("настройки защиты", self.protection),
                             ("учётные записи", self.accounts),
                             ("обновления безопасности", self.updates),
                             ("запущенные программы", self.running),
                             ("открытые порты", self.ports),
                             ("автозапуск", self.startup),
                             ("ключи SSH", self.ssh_keys),
                             ("программы с правами root", self.setuid)):
            self.progress(f"Проверяю: {title}…")
            yield from self.guarded(title, check)
        self.progress("Проверяю целостность системных файлов…")
        yield from merge([self.guarded("вирусы", self.viruses),
                          self.guarded("целостность системных файлов", self.packages)])

    def guarded(self, title, check):
        """Сбой одной проверки не отменяет остальные."""
        if self.cancelled.is_set():
            raise Cancelled
        try:
            yield from check()
        except Cancelled:
            raise
        except Exception as error:
            yield Finding("warn", f"Проверка не выполнена ({title}): {error}")

    def lines(self, command: list[str], errors: list | None = None):
        """Построчный вывод команды. В errors попадают код возврата и stderr."""
        env = {**os.environ, "LC_ALL": "C.UTF-8"}
        with tempfile.TemporaryFile("w+", errors="replace") as log:
            process = subprocess.Popen(
                ["nice", "-n", "15", *command], stdout=subprocess.PIPE, stderr=log,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                errors="surrogateescape", env=env)
            self.processes.add(process)
            try:
                if self.cancelled.is_set():  # отмена могла прийти до запуска
                    raise Cancelled
                for line in process.stdout:
                    yield line.rstrip("\n")
                code = process.wait()
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
                self.processes.discard(process)
            if self.cancelled.is_set():
                raise Cancelled
            if errors is not None:
                log.seek(0)
                errors += [code, log.read().strip()]

    def protection(self):
        if shutil.which("systemctl"):
            names = ("firewalld", "ufw", "nftables")
            if "active" not in list(self.lines(["systemctl", "is-active", *names])):
                yield Finding("warn", "Файрвол выключен",
                              "Включи: sudo systemctl enable --now firewalld")
        if shutil.which("getenforce"):
            mode = "".join(self.lines(["getenforce"]))
            if mode != "Enforcing":
                yield Finding("warn", f"SELinux не защищает систему (режим {mode})",
                              "Верни SELINUX=enforcing в /etc/selinux/config")
        if shutil.which("mokutil") and "disabled" in "".join(self.lines(["mokutil", "--sb-state"])):
            yield Finding("info", "Secure Boot выключен",
                          "Он защищает загрузку от подмены. Включается в настройках BIOS/UEFI.")
        if os.path.exists("/etc/ld.so.preload"):
            yield Finding("critical", "Есть файл /etc/ld.so.preload",
                          "Обычно его нет: так руткиты внедряются во все программы. Проверь содержимое.")

    def accounts(self):
        for line in Path("/etc/passwd").read_text(errors="replace").splitlines():
            fields = line.split(":")
            if len(fields) > 2 and fields[2] == "0" and fields[0] != "root":
                yield Finding("critical", f"У пользователя {fields[0]} права root (UID 0)",
                              "Если ты его не создавал, система могла быть взломана.")

    def updates(self):
        if not shutil.which("dnf"):
            return
        errors = []
        text = "\n".join(self.lines(["dnf", "-C", "-q", "advisory", "list", "--security",
                                     "--updates", "--json"], errors))
        if errors[0]:
            yield Finding("info", "Не удалось узнать об обновлениях безопасности",
                          "Проверь вручную: sudo dnf upgrade --security")
            return
        items = {i["name"]: i.get("severity") for i in json.loads(text or "[]")}
        if items:
            urgent = sum(s in ("Critical", "Important") for s in items.values())
            yield Finding("warn", f"Не установлено обновлений безопасности: {len(items)}, "
                                  f"из них важных: {urgent}", "Установи: sudo dnf upgrade --security")

    def running(self):
        for pid in psutil.pids():
            try:
                path = os.readlink(f"/proc/{pid}/exe")
                name = psutil.Process(pid).name()
            except (OSError, psutil.Error):
                continue
            if path.startswith(TEMP) and not path.startswith("/tmp/.mount_"):  # там живут AppImage
                yield Finding("warn", f"Программа {name} (PID {pid}) запущена из временной папки: {path}",
                              "Так часто делают вредоносные программы. Если не узнаёшь её, заверши.", path)

    def ports(self):
        found = {}
        for (ip, port), name in network.read()[0].items():
            if not ip.startswith(("127.", "::ffff:127.")) and ip != "::1":
                found[port] = name
        if found:
            text = ", ".join(f"{port} ({name})" for port, name in sorted(found.items()))
            yield Finding("info", f"Порты, открытые не только для этого компьютера: {text}",
                          "Снаружи их может закрывать файрвол. Ненужные программы лучше отключить.")

    def startup(self):
        for raw in STARTUP:
            top = Path(raw).expanduser()
            files = [top] if top.is_file() else sorted(p for p in top.rglob("*") if p.is_file())
            for path in files:
                try:
                    if path.stat().st_size > 1_000_000:
                        continue
                    text = path.read_text(errors="replace")
                except OSError:
                    continue
                text = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
                for pattern, meaning in SUSPICIOUS:
                    if pattern.search(text):
                        yield Finding("critical", f"Автозапуск {meaning}: {path}",
                                      "Открой файл и проверь, что эту строку добавил ты.", str(path))

    def ssh_keys(self):
        folder = Path("~/.ssh").expanduser()
        for path in sorted(folder.glob("*")) if folder.is_dir() else []:
            try:
                private = path.is_file() and b"PRIVATE KEY" in path.open("rb").read(100)
                if private and path.stat().st_mode & 0o077:
                    yield Finding("warn", f"Закрытый ключ доступен другим пользователям: {path}",
                                  f"Исправь: chmod 600 '{path}'", str(path))
            except OSError:
                pass

    def setuid(self):
        if not shutil.which("rpm"):
            return
        paths = []
        folders = [p for p in ("/usr", "/opt", "/etc", "/var", "/home", "/tmp") if os.path.isdir(p)]
        for path in self.lines(["find", *folders, "-xdev", "-type", "f", "-perm", "/6000"]):
            try:
                info = os.lstat(path)
            except OSError:
                continue
            if (info.st_mode & stat.S_ISUID and info.st_uid == 0) or \
                    (info.st_mode & stat.S_ISGID and info.st_gid == 0):
                paths.append(path)
        for path in paths:
            errors = []
            list(self.lines(["rpm", "-qf", path], errors))
            if errors[0]:
                yield Finding("critical", f"Программа с правами root не из пакетов системы: {path}",
                              "Через такой файл можно захватить систему. Проверь, откуда он.", path)

    def packages(self):
        if not shutil.which("rpm"):
            return
        yield from parse_verify(self.lines(["rpm", "-Va", "--nodeps", "--noscripts"]))

    def viruses(self):
        if not shutil.which("clamscan"):
            yield Finding("warn", "Вирусы не проверены: не установлен ClamAV",
                          "Установи: sudo dnf install clamav clamav-freshclam && sudo freshclam")
            return
        bases = sorted(CLAM_DB.glob("*.c?d"))
        dates = [p.stat().st_mtime for p in bases if p.name.startswith("daily")]
        if dates and time.time() - max(dates) > 7 * 86400:
            yield Finding("warn", "Базы вирусов старше недели", "Обнови: sudo freshclam")
        version = " ".join(f"{p.name}:{p.stat().st_mtime_ns}" for p in bases)

        self.progress("Ищу вирусы: составляю список файлов…")
        files, skipped = self.collect()
        with contextlib.closing(Cache(self.cache_path)) as cache:
            todo = {path: info for path, info in files.items()
                    if not cache.is_clean(path, info, version, self.quick)}
            known = self.checked = len(files) - len(todo)
            self.skipped = skipped
            yield from self.clam(todo, cache, version, known, skipped)

    def collect(self) -> tuple[dict, int]:
        """({путь: метаданные}, сколько пропущено). По ссылкам и на другие диски не ходит."""
        files, skipped = {}, 0
        limit = QUICK_SIZE if self.quick else FULL_SIZE

        def consider(path):
            nonlocal skipped
            try:
                info = os.lstat(path)
            except OSError:
                return
            if not stat.S_ISREG(info.st_mode) or not info.st_size:
                return
            if info.st_size > limit or "\n" in path or \
                    (self.quick and path.lower().endswith(MEDIA) and not is_program(path)):
                skipped += 1
            else:
                files[path] = info

        for target in self.targets:
            try:
                device = os.stat(target).st_dev
            except OSError:
                continue
            if not os.path.isdir(target):
                consider(target)
                continue
            for root, folders, names in os.walk(target):
                if self.cancelled.is_set():
                    raise Cancelled
                folders[:] = [f for f in folders if os.path.join(root, f) != self.skip
                              and self.same_device(os.path.join(root, f), device)]
                for name in names:
                    consider(os.path.join(root, name))
        return files, skipped

    @staticmethod
    def same_device(path, device):
        try:
            return os.lstat(path).st_dev == device
        except OSError:
            return False

    def clam(self, todo: dict, cache, version: str, known: int, skipped: int):
        total, size = len(todo), sum(info.st_size for info in todo.values())
        checked = unread = done = excluded = 0
        started, shown, failures = time.time(), 0.0, []
        if todo:
            self.progress(f"Ищу вирусы: загружаю базы, файлов: {spaced(total)}…")
        timer = threading.Timer(QUICK_TIME, self.expire)
        timer.daemon = True
        if self.quick:
            timer.start()
        with tempfile.TemporaryDirectory(prefix="sysguard-") as folder:
            groups = self.group_copies(todo)
            for line in self.engine({path: todo[path] for path in groups}, folder, failures):
                path, _, result = line.rpartition(": ")
                copies = groups.get(path, [path])
                if result.endswith(" FOUND"):
                    checked += len(copies)
                    threat = result.removesuffix(" FOUND")
                    if self.ignored and (threat, digest(path)) in self.ignored:
                        excluded += len(copies)
                    else:
                        for copy in copies:
                            yield Finding("critical", f"Возможная угроза {threat}: {readable(copy)}",
                                          "Не открывай файл. Бывают ложные срабатывания, особенно в "
                                          "играх: проверь его на virustotal.com.", copy, threat)
                elif result in ("OK", "Empty file"):
                    checked += len(copies)
                    for copy in copies:
                        if copy in todo:
                            cache.add(copy, todo[copy], version, self.quick)
                elif result.endswith(("ERROR", "WARNING")) or "Access denied" in result:
                    unread += len(copies)
                else:
                    continue
                done += sum(todo[copy].st_size for copy in copies if copy in todo)
                if time.time() - shown > 0.3:
                    shown = time.time()
                    self.amount(100 * done // max(size, 1), checked + unread, total)
                    self.progress(f"Ищу вирусы: {spaced(checked + unread)} из {spaced(total)} файлов, "
                                  f"прошло {duration(shown - started)}", readable(path))
        timer.cancel()
        self.checked += checked
        self.remaining = total - checked - unread if self.expired.is_set() else 0
        if failures:
            yield Finding("warn", f"Вирусы проверены не полностью, ошибка ClamAV: {failures[0]}",
                          "Если нет баз, скачай их: sudo freshclam")
        notes = [f"ClamAV проверил файлов: {checked}"]
        if known:
            notes.append(f"не менялись с прошлой проверки: {known}")
        if skipped:
            notes.append(f"пропущено: {skipped}")
        if self.remaining:
            notes.append(f"осталось на следующий раз: {self.remaining}")
        if excluded:
            notes.append(f"признано безопасным тобой: {excluded}")
        if unread:
            notes.append(f"не удалось прочитать: {unread}")
        advice = ("Быстрая проверка пропускает видео, картинки, ресурсы игр и файлы больше 25 МБ."
                  if self.quick else "Файлы больше 100 МБ не проверяются.")
        if not shutil.which(CLAMD):
            advice += " Ускорить проверку в несколько раз: sudo dnf install clamd"
        yield Finding("info", ", ".join(notes), advice)

    def group_copies(self, files: dict) -> dict:
        """{файл: [он сам и его точные копии]}. Одинаковое содержимое проверяется один раз."""
        sizes = {}
        for path, info in files.items():
            sizes.setdefault(info.st_size, []).append(path)
        groups = {}
        for paths in sizes.values():
            if len(paths) == 1:
                groups[paths[0]] = paths
                continue
            same = {}
            for path in paths:
                if self.cancelled.is_set():
                    raise Cancelled
                key = digest(path) or path
                same.setdefault(key, []).append(path)
            groups.update((copies[0], copies) for copies in same.values())
        return groups

    def engine(self, files: dict, folder: str, failures: list):
        """Ответы ClamAV в виде «путь: результат»."""
        if not files:
            return
        if shutil.which(CLAMD):
            try:
                process, address = self.start_clamd(folder)
            except OSError:
                pass  # не запустился: медленный, но надёжный способ ниже
            else:
                try:
                    jobs = queue.SimpleQueue()
                    for path in split(files, 1)[0]:
                        jobs.put(path)
                    yield from merge([self.ask_clamd(jobs, process, address, failures)
                                      for _ in range(threads())])
                finally:
                    process.kill()
                    process.wait()
                    self.processes.discard(process)
                return
        parts = split(files, worker_count(len(files), sum(i.st_size for i in files.values())))
        yield from merge([self.clam_part(part, os.path.join(folder, str(n)), failures)
                          for n, part in enumerate(parts)])

    def start_clamd(self, folder: str):
        """Свой временный clamd без прав администратора. OSError, если не запустился."""
        address, config = os.path.join(folder, "clamd.sock"), os.path.join(folder, "clamd.conf")
        limits = (f"MaxFileSize {QUICK_SIZE}\nMaxScanSize 100M\nMaxScanTime 10000\n" if self.quick
                  else "MaxFileSize 100M\n")
        Path(config).write_text(f"LocalSocket {address}\nLocalSocketMode 600\nForeground yes\n"
                                f"DatabaseDirectory {CLAM_DB}\nTemporaryDirectory {folder}\n"
                                f"MaxThreads {threads()}\nMaxQueue {threads() * 4}\n{limits}")
        with open(os.path.join(folder, "clamd.log"), "wb") as log:
            process = subprocess.Popen(["nice", "-n", "15", CLAMD, "-c", config], stdout=log,
                                       stderr=log, stdin=subprocess.DEVNULL)
        self.processes.add(process)
        deadline = time.time() + 60
        while process.poll() is None and time.time() < deadline:
            if self.cancelled.is_set() or self.expired.is_set():
                break
            try:
                if ask(address, b"zPING\0") == "PONG":
                    return process, address
            except OSError:
                pass
            time.sleep(0.1)
        process.kill()
        process.wait()
        self.processes.discard(process)
        if self.cancelled.is_set():
            raise Cancelled
        raise OSError("clamd не запустился")

    def ask_clamd(self, jobs, process, address: str, failures: list):
        while not self.expired.is_set():
            if self.cancelled.is_set():
                raise Cancelled
            try:
                path = jobs.get_nowait()
            except queue.Empty:
                return
            try:
                answer = ask(address, b"zSCAN " + os.fsencode(path) + b"\0")
            except OSError:
                answer = ""
            if answer:
                yield answer
            elif self.cancelled.is_set() or self.expired.is_set():
                continue
            else:
                time.sleep(0.2)
                if process.poll() is not None:
                    failures.append("clamd неожиданно завершился")
                    return
                yield f"{path}: ERROR"

    def clam_part(self, paths: list[str], list_file: str, failures: list):
        with open(list_file, "wb") as file:
            file.write(b"".join(os.fsencode(p) + b"\n" for p in paths))
        limits = ["--max-scansize=100M", f"--max-filesize={QUICK_SIZE}",
                  "--max-scantime=10000"] if self.quick else []
        errors, answers = [], 0
        if self.expired.is_set():
            return
        for line in self.lines(["clamscan", "--stdout", "--no-summary", *limits,
                                f"--tempdir={os.path.dirname(list_file)}",
                                f"--file-list={list_file}"], errors):
            answers += line.endswith((": OK", " FOUND"))
            yield line
        # Код 2 бывает и из-за одного нечитаемого файла, поэтому сбой: ни одного ответа
        if self.expired.is_set():
            return
        if errors[0] not in (0, 1) and (not answers or errors[0] != 2):
            failures.append(errors[1].splitlines()[-1] if errors[1] else f"код {errors[0]}")


class Cache:
    """Помнит чистые файлы. Любое изменение файла меняет ctime, и он проверяется заново."""

    def __init__(self, path):
        if path is None:
            path = ":memory:"
        else:
            Path(path).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.open(path)
        except sqlite3.DatabaseError:  # испорченный кэш не жалко
            Path(path).unlink(missing_ok=True)
            self.open(path)
        self.pending = 0

    def open(self, path):
        self.db = sqlite3.connect(path, timeout=60)  # кэш может быть занят второй проверкой
        self.db.execute("CREATE TABLE IF NOT EXISTS clean (path BLOB PRIMARY KEY, meta TEXT, "
                        "version TEXT, quick INTEGER, time REAL)")
        self.db.execute("DELETE FROM clean WHERE time < ?", (time.time() - 30 * 86400,))
        self.db.commit()

    @staticmethod
    def meta(info):
        return f"{info.st_ctime_ns} {info.st_mtime_ns} {info.st_size} {info.st_ino} {info.st_dev}"

    def is_clean(self, path, info, version, quick):
        row = self.db.execute("SELECT meta, version, quick, time FROM clean WHERE path = ?",
                              (os.fsencode(path),)).fetchone()
        if not row or row[0] != self.meta(info):
            return False
        if quick:  # свежим базам быстрая проверка даёт до недели отсрочки
            return row[1] == version or time.time() - row[3] < QUICK_TRUST
        return row[1] == version and not row[2]

    def add(self, path, info, version, quick):
        self.db.execute("INSERT OR REPLACE INTO clean VALUES (?, ?, ?, ?, ?)",
                        (os.fsencode(path), self.meta(info), version, int(quick), time.time()))
        self.pending += 1
        if self.pending >= 500:
            self.db.commit()
            self.pending = 0

    def close(self):  # вызывается и при остановке, поэтому проверка продолжится с этого места
        self.db.commit()
        self.db.close()


def is_program(path: str) -> bool:
    """Программа или скрипт, даже если файл назван картинкой."""
    try:
        with open(path, "rb") as file:
            return file.read(4).startswith((b"\x7fELF", b"MZ", b"#!"))
    except OSError:
        return False


def digest(path: str) -> str:
    """Отпечаток содержимого, пустой, если файл не прочитать."""
    try:
        with open(path, "rb") as file:
            return hashlib.file_digest(file, "sha256").hexdigest()
    except OSError:
        return ""


def spaced(number: int) -> str:
    return f"{number:,}".replace(",", "\u00a0")


def readable(path: str) -> str:
    return path.encode("utf-8", "replace").decode()


def duration(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02}"


def threads() -> int:
    """Почти весь процессор: два потока остаются системе, а nice уступает другим программам."""
    return max(1, (os.cpu_count() or 2) - 2)


def ask(address: str, command: bytes) -> str:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(address)
        client.sendall(command)
        answer = b""
        while data := client.recv(4096):
            answer += data
    return os.fsdecode(answer.rstrip(b"\0"))


def worker_count(files: int, size: int) -> int:
    """Каждый процесс держит в памяти свои базы, поэтому их число ограничено."""
    useful = 1 + max(size // 100_000_000, files // 1000)
    memory = psutil.virtual_memory().available // CLAM_MEMORY
    return max(1, min(MAX_WORKERS, (os.cpu_count() or 2) // 2, memory, useful))


def split(files: dict, count: int) -> list[list[str]]:
    """Делит файлы поровну по объёму. Впереди недавно появившиеся, из них сначала маленькие."""
    parts = [(0, n, []) for n in range(count)]
    for path in sorted(files, key=lambda p: (-int(files[p].st_ctime // 86400), files[p].st_size)):
        load, n, part = heapq.heappop(parts)
        part.append(path)
        heapq.heappush(parts, (load + files[path].st_size + 50_000, n, part))
    return [part for _, _, part in parts if part]


def merge(generators: list):
    """Выполняет генераторы параллельно, отдавая результаты по мере готовности."""
    results = queue.Queue()

    def drain(generator):
        error = None
        try:
            for item in generator:
                results.put((item, None, False))
        except Exception as problem:
            error = problem
        results.put((None, error, True))

    for generator in generators:
        threading.Thread(target=drain, args=(generator,), daemon=True).start()
    left, failure = len(generators), None
    while left:
        item, error, finished = results.get()
        if finished:
            left -= 1
            failure = failure or error
        else:
            yield item
    if failure:
        raise failure


def parse_verify(lines):
    """Разбирает вывод rpm -Va: изменённое содержимое файлов, которые менять не должны."""
    unread = 0
    for line in lines:
        if line.startswith("missing"):
            continue  # в основном папки, закрытые от обычного пользователя
        match = re.match(r"(\S{9})\s+(?:([cdglnr])\s+)?(/.*)", line)
        if not match:
            continue
        flags, kind, path = match.groups()
        if flags[2] == "5" and kind is None:
            yield Finding("critical", f"Системный файл отличается от оригинала: {path}",
                          "Узнай пакет (rpm -qf файл) и переустанови его: sudo dnf reinstall пакет", path)
        elif flags[2] == "?":
            unread += 1
    if unread:
        yield Finding("info", f"Без прав администратора не проверено системных файлов: {unread}",
                      "Полная проверка: sudo rpm -Va")

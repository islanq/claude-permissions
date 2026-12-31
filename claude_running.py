"""Finds running Claude programs, and tells whether they use saved settings.

Claude Code reads settings when it starts and picks up most later changes by
itself. It does not say which it has loaded, so this compares the time of a
change with the time each program started.
"""

import ctypes
import json
import os
import re
import subprocess
import time

from collections import namedtuple
from ctypes import wintypes
from pathlib import Path


# "started" is in seconds since 1970, like time.time().
Program = namedtuple("Program", "pid parent path started")

# When a settings file last changed, and when it was last saved here with a
# change that running sessions do not pick up (or None).
Save = namedtuple("Save", "time restart")

# What the check found.
NOT_SAVED = "not saved"         # There are no settings yet.
NOT_RUNNING = "not running"
IN_USE = "in use"               # Claude started after the last change.
LIKELY = "likely in use"        # Claude picks up such changes by itself.
NEEDS_RESTART = "needs restart"


def check_saves(saves, programs):
    """Return one of the results above."""

    if not saves:
        return NOT_SAVED

    if not programs:
        return NOT_RUNNING

    oldest = min(program.started for program in programs)

    if any(save.restart and oldest < save.restart for save in saves):
        return NEEDS_RESTART

    return LIKELY if any(oldest < save.time for save in saves) else IN_USE


def record_save(folder, needs_restart):
    """Remember the time of a save in the folder with a file's backups."""

    earlier = read_save(folder)
    now = time.time()
    save = Save(now, now if needs_restart else earlier and earlier.restart)

    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "saved.json").write_text(
            json.dumps(save._asdict()), encoding="utf-8"
        )
    except OSError:
        pass        # The settings are saved. Only the reminder is lost.


def read_save(folder):
    try:
        data = json.loads((folder / "saved.json").read_text("utf-8"))
        restart = data["restart"]
        return Save(
            float(data["time"]), None if restart is None else float(restart)
        )
    except (OSError, ValueError, TypeError, KeyError):
        return None


def last_change(path, folder):
    """Return when a settings file last changed, here or anywhere else.

    folder holds the file's backups. Only saves with this app tell whether
    the change needs a restart. None means that there is no file.
    """

    saved = read_save(folder)

    try:
        changed = path.stat().st_mtime
    except OSError:
        return saved

    if saved is None:
        return Save(changed, None)

    return Save(max(changed, saved.time), saved.restart)


# ---------------------------------------------------------- Running programs

def running_claude():
    """List running Claude programs, without those they started themselves."""

    try:
        table = _windows_programs() if os.name == "nt" else _linux_programs()
    except OSError:
        return []

    return [
        program for program in table.values()
        if program.started and program.parent not in table
    ]


def is_desktop(program):
    """Tell the desktop app from Claude Code in a terminal."""

    return bool(re.search(
        r"\\WindowsApps\\Claude_|\\AnthropicClaude\\", program.path, re.I
    ))


def _linux_programs():
    ticks = os.sysconf("SC_CLK_TCK")
    boot = next(
        int(line.split()[1])
        for line in Path("/proc/stat").read_text().splitlines()
        if line.startswith("btime ")
    )
    table = {}

    for folder in Path("/proc").iterdir():
        if not folder.name.isdigit():
            continue

        try:
            # The name is in parentheses and can itself contain any of them.
            head, _, rest = (folder / "stat").read_text().rpartition(")")
            fields = rest.split()

            if head.partition("(")[2] == "claude":
                pid = int(folder.name)
                table[pid] = Program(
                    pid, int(fields[1]), "", boot + int(fields[19]) / ticks
                )
        except (OSError, IndexError, ValueError):
            continue            # It ended just now.

    return table


class ProcessEntry(ctypes.Structure):
    """PROCESSENTRY32W, one line of the list of running programs."""

    _fields_ = [
        ("size", wintypes.DWORD), ("usage", wintypes.DWORD),
        ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
        ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD), ("priority", wintypes.LONG),
        ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260)
    ]


def _process_list():
    """Return {pid: (parent, file name)} for every program on Windows."""

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snapshot = wintypes.HANDLE(kernel.CreateToolhelp32Snapshot(2, 0))

    if snapshot.value == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())

    entry = ProcessEntry(size=ctypes.sizeof(ProcessEntry))
    found = {}

    try:
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))

        while more:
            found[entry.pid] = entry.parent, entry.name
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)

    return found


def _details(pid):
    """Return (path, start as FILETIME), or None if it cannot be read."""

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wintypes.HANDLE
    limited_information = 0x1000
    handle = wintypes.HANDLE(kernel.OpenProcess(limited_information, 0, pid))

    if not handle:
        return None

    times = [wintypes.FILETIME() for _ in range(4)]
    text = ctypes.create_unicode_buffer(32768)
    length = wintypes.DWORD(len(text))

    try:
        if not kernel.GetProcessTimes(
            handle, *map(ctypes.byref, times)
        ) or not kernel.QueryFullProcessImageNameW(
            handle, 0, text, ctypes.byref(length)
        ):
            return None
    finally:
        kernel.CloseHandle(handle)

    return text.value, times[0]


def _windows_programs():
    table = {}

    for pid, (parent, name) in _process_list().items():
        if name.lower() != "claude.exe":
            continue

        details = _details(pid)
        path, started = details or ("", None)
        table[pid] = Program(pid, parent, path, started and (
            # Counted in units of 100 ns since 1601.
            ((started.dwHighDateTime << 32) + started.dwLowDateTime) / 1e7
            - 11644473600
        ))

    return table


# ------------------------------------------------------------------- Restart

class UniqueProcess(ctypes.Structure):
    """RM_UNIQUE_PROCESS. The time tells reused process numbers apart."""

    _fields_ = [("pid", wintypes.DWORD), ("started", wintypes.FILETIME)]


def started_by(pid):
    """Tell whether this app was started by that program, or below it."""

    processes = _process_list()
    current, seen = os.getpid(), set()

    while current in processes and current not in seen:
        if current == pid:
            return True

        seen.add(current)
        current = processes[current][0]

    return False


def close_program(pid):
    """Ask a program to close, the way installers and Windows itself do.

    Returns whether it agreed. Nothing is forced.
    """

    details = _details(pid)

    if not details:
        return False

    manager = ctypes.WinDLL("rstrtmgr")
    session = wintypes.DWORD()
    key = ctypes.create_unicode_buffer(33)

    if manager.RmStartSession(ctypes.byref(session), 0, key):
        return False

    try:
        target = UniqueProcess(pid, details[1])
        return not (
            manager.RmRegisterResources(
                session, 0, None, 1, ctypes.byref(target), 0, None
            ) or manager.RmShutdown(session, 0, None)
        )
    finally:
        manager.RmEndSession(session)


def start_command(path):
    """Return the command that opens the desktop app again."""

    # Apps from a package cannot be started by their path.
    package = re.search(
        r"\\WindowsApps\\(\w+)_[^\\]*__(\w+)\\", path, re.I
    )

    if package:
        name = f"{package[1]}_{package[2]}!Claude"
        return ["explorer.exe", f"shell:AppsFolder\\{name}"]

    return [path]


def restart_desktop(program, wait=20):
    """Close the desktop app and open it again. Returns whether it worked."""

    if not close_program(program.pid):
        return False

    deadline = time.monotonic() + wait

    while any(other.pid == program.pid for other in running_claude()):
        if time.monotonic() > deadline:
            return False

        time.sleep(0.2)

    subprocess.Popen(start_command(program.path))
    return True

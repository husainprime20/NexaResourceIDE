"""Fail-closed checks that refuse to patch an executable while it is running.

The file-replacement API is atomic, but replacing a process image while the
application is active can leave the running process and next launch observing
different bytes. Windows process inspection uses Toolhelp + the full image
path; Linux uses /proc. When a same-named Windows process cannot be queried,
we conservatively treat it as a match rather than risking a write.
"""

import os
import sys


class ProcessCheckError(RuntimeError):
    """The process list could not be inspected reliably."""


def _normalized(path):
    value = os.path.realpath(os.path.abspath(os.fspath(path)))
    return os.path.normcase(value).casefold()


def _basename(path):
    return os.path.basename(os.fspath(path)).casefold()


def matching_processes(target_path, entries):
    """Pure matcher used by the platform enumerators and unit tests.

    Entries are mappings with ``pid``, ``image_name`` and optional ``path``.
    A known full path must match exactly. If the OS denied access to the path,
    a same-named process is treated as a possible match (fail closed).
    """
    target = _normalized(target_path)
    target_name = _basename(target_path)
    matches = []
    for entry in entries:
        image_path = entry.get('path')
        image_name = entry.get('image_name') or (os.path.basename(image_path) if image_path else '')
        if image_path:
            try:
                if _normalized(image_path) == target:
                    matches.append(dict(entry))
            except (OSError, TypeError, ValueError):
                if _basename(image_name) == target_name:
                    matches.append(dict(entry))
        elif _basename(image_name) == target_name:
            matches.append(dict(entry))
    return matches


def _windows_process_entries(target_name=None):
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    ERROR_NO_MORE_FILES = 18
    MAX_PATH = 260

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ('dwSize', wintypes.DWORD),
            ('cntUsage', wintypes.DWORD),
            ('th32ProcessID', wintypes.DWORD),
            ('th32DefaultHeapID', ctypes.c_size_t),
            ('th32ModuleID', wintypes.DWORD),
            ('cntThreads', wintypes.DWORD),
            ('th32ParentProcessID', wintypes.DWORD),
            ('pcPriClassBase', ctypes.c_long),
            ('dwFlags', wintypes.DWORD),
            ('szExeFile', wintypes.WCHAR * MAX_PATH),
        ]

    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    invalid_handle = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid_handle:
        code = ctypes.get_last_error()
        raise ProcessCheckError(f'CreateToolhelp32Snapshot failed with Windows error {code}')

    entries = []
    try:
        item = PROCESSENTRY32W()
        item.dwSize = ctypes.sizeof(item)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(item)):
            code = ctypes.get_last_error()
            if code == ERROR_NO_MORE_FILES:
                return entries
            raise ProcessCheckError(f'Process32FirstW failed with Windows error {code}')

        while True:
            pid = int(item.th32ProcessID)
            image_name = str(item.szExeFile)
            if target_name is None or image_name.casefold() == target_name.casefold():
                image_path = None
                handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if handle:
                    try:
                        buffer = ctypes.create_unicode_buffer(32768)
                        length = wintypes.DWORD(len(buffer))
                        if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)):
                            image_path = buffer.value[:length.value]
                    finally:
                        kernel32.CloseHandle(handle)
                entries.append({'pid': pid, 'image_name': image_name, 'path': image_path})

            item.dwSize = ctypes.sizeof(item)
            if not kernel32.Process32NextW(snapshot, ctypes.byref(item)):
                code = ctypes.get_last_error()
                if code not in (ERROR_NO_MORE_FILES, 0):
                    raise ProcessCheckError(f'Process32NextW failed with Windows error {code}')
                break
    finally:
        kernel32.CloseHandle(snapshot)
    return entries


def _proc_process_entries():
    proc = '/proc'
    if not os.path.isdir(proc):
        raise ProcessCheckError('process inspection is not supported on this platform')
    entries = []
    try:
        children = list(os.scandir(proc))
    except OSError as exc:
        raise ProcessCheckError(f'cannot enumerate /proc: {exc}') from exc
    for child in children:
        if not child.name.isdigit():
            continue
        pid = int(child.name)
        process_dir = os.path.join(proc, child.name)
        try:
            image_path = os.readlink(os.path.join(process_dir, 'exe'))
        except OSError:
            continue
        if image_path.endswith(' (deleted)'):
            image_path = image_path[:-10]
        try:
            with open(os.path.join(process_dir, 'comm'), 'r', encoding='utf-8', errors='replace') as fh:
                image_name = fh.read().strip()
        except OSError:
            image_name = os.path.basename(image_path)
        entries.append({'pid': pid, 'image_name': image_name, 'path': image_path})
    return entries


def processes_using_path(target_path):
    """Return processes whose executable image matches ``target_path``.

    Unsupported platforms fail closed instead of silently allowing a write.
    """
    if os.name == 'nt':
        entries = _windows_process_entries(_basename(target_path))
    elif sys.platform.startswith('linux'):
        entries = _proc_process_entries()
    else:
        raise ProcessCheckError(f'process inspection is not implemented for {sys.platform}')
    return matching_processes(target_path, entries)


def assert_not_running(target_path):
    """Raise ProcessCheckError unless the target image is definitely stopped."""
    try:
        matches = processes_using_path(target_path)
    except ProcessCheckError:
        raise
    except Exception as exc:
        raise ProcessCheckError(f'cannot safely inspect running processes: {exc}') from exc
    if matches:
        labels = []
        for item in matches[:5]:
            pid = item.get('pid')
            name = item.get('image_name') or os.path.basename(item.get('path') or target_path)
            labels.append(f'{name} (PID {pid})' if pid is not None else name)
        more = f' and {len(matches) - 5} more' if len(matches) > 5 else ''
        raise ProcessCheckError(
            f'target is currently running: {", ".join(labels)}{more}; close it before patching')

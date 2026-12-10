"""
NexaResource IDE — atomic Qt resource writes for PE binaries.

Try a Qt-compatible in-place refit first. If the new record cannot fit, the
relocation engine appends it to a mapped PE section (a new section when header
room exists, otherwise safe growth of the containing section). Both paths
update the resource tree and verify the whole pool before touching disk.

uncompressed (FLAG_FILE)
    [be32 stored_size][payload]

compressed (FLAG_FILE_COMP)
    [be32 stored_size][qCompress payload: be32 uncompressed_size + zlib stream]
    writes use Qt's qCompress wire format, and the size includes its four-byte
    prefix. Compression-level refits must fit the original stored slot; if not,
    the payload is relocated without a resource-slot byte ceiling.

Windows hard rule: NEVER open the original target binary for writing. A running
(or read-only / flagged) .exe may refuse replacement (ERROR_INVALID_PARAMETER
→ EINVAL, or ACCESS_DENIED). Instead we:

  1. write the complete new image to a temp file in the same directory
     (create + fsync),
  2. keep/copy the original at `<file>.bak` (once — the first backup is
     preserved for the whole session),
  3. os.replace(temp → target) where the filesystem allows it; if the image is
     mapped/running, fall back to rename-swap (original → <file>.pre-swap,
     then temp → target), restoring the original if the swap fails.

Every public operation verifies the result by reading the file back.
"""

import hashlib
import os
import shutil
import stat
import struct
import zlib

from core.qt_resources import (
    FLAG_FILE, FLAG_FILE_COMP, in_range, read_be32, qcompress_payload,
)


def backup_file(path, suffix=".bak"):
    backup = path + suffix
    if not os.path.exists(backup):
        shutil.copy2(path, backup)
    return backup


def _clear_readonly(path):
    """Best-effort: drop the Windows READONLY attribute (no-op elsewhere)."""
    if os.name != "nt":
        return
    try:
        mode = os.stat(path).st_mode
        os.chmod(path, mode | stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def replace_binary_atomic(path, data, backup_path=None):
    """
    Replace `path` with `data` (bytes) without ever opening the original for
    writing. Returns the backup path used. Restores the original on failure.
    """
    backup_path = backup_path or (path + ".bak")
    target_dir = os.path.dirname(os.path.abspath(path)) or "."
    base = os.path.basename(path)
    tmp = os.path.join(target_dir, f".{base}.nexaresource-{os.getpid()}.tmp")

    _clear_readonly(path)

    # 1. write temp image completely and fsync it
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
    except OSError as exc:
        raise OSError(f"tmp file not writable in {target_dir}: {exc}") from exc

    # 2. preserve the original as .bak (first copy wins)
    try:
        backup_file(path, suffix=".bak")
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise OSError(f"backup failed: {exc} — target left untouched") from exc

    # 3. swap into place
    try:
        os.replace(tmp, path)
        return backup_path
    except OSError:
        pass  # running/mapped image — rename-swap below

    pre_swap = path + ".pre-swap"
    try:
        if os.path.exists(pre_swap):
            os.remove(pre_swap)
    except OSError:
        pre_swap = path + f".pre-swap-{os.getpid()}"

    try:
        os.rename(path, pre_swap)          # allowed on a running image
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise OSError(
            f"cannot replace {base}: {exc} — close the running program or "
            f"run as administrator, then try again") from exc

    try:
        os.replace(tmp, path)
    except OSError:
        # restore the original image
        try:
            os.rename(pre_swap, path)
        except OSError:
            pass
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise OSError("swap failed — original restored from pre-swap")

    try:
        os.remove(pre_swap)
    except OSError:
        pass  # left on disk; harmless copy of the original
    return backup_path


def _fit_candidates(content):
    """
    Build (name, qCompress_payload) candidates for Qt resource records.

    BlueStacks' Qt loader calls qUncompress() on the whole stored payload.
    Therefore each candidate MUST be Qt's `[BE32 raw size][zlib stream]`
    format; raw zlib or zstd streams may decode in our editor but are not
    valid Qt resource payloads. Vary zlib's compression level only, retaining
    the qCompress size prefix in every candidate and in the slot budget.
    """
    content = bytes(content)
    return [
        (f"qCompress-zlib-{level}", qcompress_payload(content, level))
        for level in (9, 6, 3, 1)
    ]


def schedule_replace_on_reboot(target, source):
    """
    Register source -> target for replacement at the next boot via
    MoveFileEx(MOVEFILE_DELAY_UNTIL_REBOOT | MOVEFILE_REPLACE_EXISTING).
    Works even while `target` is locked by a running process — Windows
    applies it at session start before the file is needed. Needs admin
    rights (writes PendingFileRenameOperations).
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        MOVEFILE_REPLACE_EXISTING = 0x1
        MOVEFILE_DELAY_UNTIL_REBOOT = 0x4
        MOVEFILE_WRITE_THROUGH = 0x8
        return bool(ctypes.windll.kernel32.MoveFileExW(
            str(source), str(target),
            MOVEFILE_REPLACE_EXISTING | MOVEFILE_DELAY_UNTIL_REBOOT | MOVEFILE_WRITE_THROUGH))
    except Exception:
        return False


def stage_pending(target, image, cause):
    """
    Last-resort path when `target` cannot be replaced now (e.g. the running
    executable holds it): write the patched image next to the target and ask
    Windows to apply it on next reboot. Returns (staged_path_or_None, message).
    """
    staged = target + '.nexaresource-pending'
    if not os.path.isfile(target + '.bak'):
        return None, (f"staging refused: no .bak backup exists for {os.path.basename(target)}; "
                      f"the target remains untouched")
    tmp = staged + f'.{os.getpid()}.tmp'
    try:
        with open(tmp, 'wb') as fh:
            fh.write(image)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, staged)
        expected = hashlib.sha256(image).digest()
        actual = hashlib.sha256()
        with open(staged, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b''):
                actual.update(chunk)
        if actual.digest() != expected:
            raise OSError('staged copy SHA-256 verification failed')
    except OSError as e2:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return None, (f"file is locked and the staged copy could not be written and verified ({e2}). "
                      f"Original untouched.")
    if schedule_replace_on_reboot(target, staged):
        return staged, (f"file is locked by the running process — patched image staged as "
                        f"{os.path.basename(staged)} and scheduled to be applied automatically "
                        f"on the next reboot; the target remains unchanged until reboot")
    return staged, (f"file is locked by the running process — the target remains unchanged. "
                    f"Close BlueStacks/HD-Player.exe or run the IDE as administrator, then "
                    f"Rebuild. The patched image is kept at {os.path.basename(staged)}")


def patch_entry(data, file_info, new_content):
    """
    Compute an in-place patch. `data` must be a writable bytearray of the
    whole binary image. Returns (ok: bool, msg: str).
    """
    entry = file_info.get("entry_offset", 0)
    flags = file_info.get("flags", FLAG_FILE)

    if not in_range(data, entry, 4):
        return False, "entry offset out of range — resource table may be inconsistent"

    if flags == FLAG_FILE:
        old_size = read_be32(data, entry)
        if len(new_content) > old_size:
            return False, (f"edit is {len(new_content):,} bytes — the slot only holds {old_size:,}. "
                           f"Shrink the edit or extract the file, change it, and patch again.")
        data[entry:entry + 4] = struct.pack(">I", len(new_content))
        data[entry + 4:entry + 4 + len(new_content)] = new_content
        tail = old_size - len(new_content)
        if tail:
            data[entry + 4 + len(new_content):entry + 4 + old_size] = b"\x00" * tail
        return True, f"patched {len(new_content):,} bytes (slot {old_size:,})"

    if flags == FLAG_FILE_COMP:
        old_stored = read_be32(data, entry)
        if not in_range(data, entry + 4, old_stored):
            return False, "compressed Qt payload is out of range — resource table may be inconsistent"
        old_uncompressed = read_be32(data, entry + 4) if old_stored >= 4 else 0
        best_name, new_payload = min(_fit_candidates(bytes(new_content)), key=lambda x: len(x[1]))
        if len(new_payload) > old_stored:
            shortfall = len(new_payload) - old_stored
            return False, (f"Qt qCompress payload is {len(new_payload):,} bytes after refit "
                           f"({best_name}) — the resource slot only holds {old_stored:,} "
                           f"(short by {shortfall:,}). Original source was "
                           f"{old_uncompressed:,} bytes; relocate or reduce the edit.")
        # The first word is the byte-size of the complete qCompress payload,
        # including its own BE32 uncompressed-size prefix. This exact layout
        # is what qUncompress(entry + 4, stored_size) in Qt expects.
        data[entry:entry + 4] = struct.pack(">I", len(new_payload))
        data[entry + 4:entry + 4 + len(new_payload)] = new_payload
        tail = old_stored - len(new_payload)
        if tail:
            data[entry + 4 + len(new_payload):entry + 4 + old_stored] = b"\x00" * tail
        return True, (f"patched {len(new_content):,} bytes → {len(new_payload):,} Qt qCompress "
                      f"({best_name}, slot {old_stored:,})")

    return False, f"entry is not a file resource (flags={flags}) — only QML/JS/images/text can be patched"


def patch_file(path, file_info, new_content):
    """
    Patch a resource inside an on-disk binary (never opens the original for
    writing — uses replace_binary_atomic). Returns (ok, msg, backup_path).
    Verifies the patched file by reading the entry back; restores the .bak
    if verification fails.

    If the Qt-compatible qCompress payload cannot fit the slot, the edit is
    relocated into a mapped PE section via core.pe_relocate instead of being
    refused. QML/JS timestamps and matching embedded/runtime caches are updated
    before the atomic replace, so Qt—not just this editor—loads the source.
    """
    with open(path, "rb") as fh:
        data = bytearray(fh.read())

    flags = file_info.get('flags')
    entry = file_info.get('entry_offset', 0)
    in_place = False
    if flags in (FLAG_FILE, FLAG_FILE_COMP) and in_range(data, entry, 4):
        old_size = read_be32(data, entry)
        if flags == FLAG_FILE:
            in_place = len(new_content) <= old_size
        else:
            in_place = min(len(c) for _, c in _fit_candidates(bytes(new_content))) <= old_size

    if not in_place:
        if flags in (FLAG_FILE, FLAG_FILE_COMP):
            try:
                from core import pe_relocate
            except Exception as exc:
                return False, f"resource slot too small and relocation engine failed to load — {exc}", None
            return pe_relocate.relocate_file(path, file_info, new_content)
        ok, msg = patch_entry(data, file_info, new_content)
        return False, msg, None

    ok, msg = patch_entry(data, file_info, new_content)
    if not ok:
        return False, msg, None

    # A valid resource rewrite is not enough if Qt continues loading a cached
    # QV4 unit. Mirror the runtime invalidation performed by the native
    # customizer before committing the image; refusal leaves the EXE untouched.
    from core import qt_resources
    runtime = qt_resources.prepare_resource_runtime(data, file_info)
    if not runtime.get('ok'):
        return False, runtime.get('error', 'Qt runtime cache invalidation failed'), None

    with open(path, "rb") as fh:
        if fh.read() == bytes(data):
            return True, "unchanged — content identical to what is already patched in", None

    try:
        backup = replace_binary_atomic(path, bytes(data))
    except OSError as exc:
        staged, msg2 = stage_pending(path, bytes(data), exc)
        return False, msg2, staged

    # verify: read the entry back and compare round-trip
    from core.qt_resources import read_file
    with open(path, "rb") as fh:
        verify_data = fh.read()
    roundtrip = read_file(verify_data, file_info)
    if roundtrip != bytes(new_content):
        # verification failed — restore the backup image
        try:
            backup_bytes = open(path + ".bak", "rb").read()
            replace_binary_atomic(path, backup_bytes, backup_path=None)
            return False, f"patch verification FAILED — original restored from backup", backup
        except Exception:
            return False, f"patch verification FAILED and restore failed — manual restore needed: {path}.bak", backup

    cache_count = 0
    if runtime.get('source_names'):
        cache_count = qt_resources.clear_source_qml_cache(
            path, runtime['source_names'], runtime.get('identifiers'))
        msg += (f" · Qt runtime refreshed: {runtime.get('timestamps', 0)} source timestamp(s), "
                f"{runtime.get('embedded_units', 0)} embedded QML cache(s), "
                f"{runtime.get('raw_units', 0)} raw QV4 unit(s) invalidated, "
                f"{cache_count} disk cache file(s) cleared")
    return True, f"{msg} · backup: {os.path.basename(backup)}", backup


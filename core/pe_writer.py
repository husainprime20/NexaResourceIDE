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

Hard safety rule: NEVER open the original target binary for writing and NEVER
rename it out of the way to bypass an OS lock. Instead we:

  1. write the complete candidate image to a unique temp file in the same
     directory and fsync it,
  2. preserve the exact pre-write bytes at `<file>.bak` (first backup wins),
  3. confirm the target still matches the image that was scanned, then perform
     one atomic `os.replace(temp → target)`; if the OS refuses, leave the target
     untouched and report failure.

Every public operation verifies the result by reading the file back.
"""

import os
import shutil
import stat
import struct
import zlib

from core.qt_resources import (
    FLAG_FILE, FLAG_FILE_COMP, in_range, read_be32, qcompress_payload,
)


def backup_file(path, suffix=".bak", expected_bytes=None):
    """Keep the first backup; when supplied, save the exact scanned image."""
    backup = path + suffix
    if os.path.exists(backup):
        return backup
    if expected_bytes is None:
        shutil.copy2(path, backup)
        return backup

    mode = 0o600
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except OSError:
        pass
    try:
        fd = os.open(backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, mode)
    except FileExistsError:
        return backup
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(expected_bytes)
            fh.flush()
            os.fsync(fh.fileno())
    except Exception:
        try:
            os.remove(backup)
        except OSError:
            pass
        raise
    return backup


def _read_target(path):
    with open(path, "rb") as fh:
        return fh.read()


def _assert_expected(path, expected_original):
    if expected_original is None:
        return
    try:
        current = _read_target(path)
    except OSError as exc:
        raise OSError(f"cannot re-read target before replacement: {exc}") from exc
    if current != expected_original:
        raise OSError("target changed since it was scanned; no replacement was made")


def has_authenticode_certificate_table(image):
    """Return True when a bounded WIN_CERTIFICATE Authenticode record exists.

    This is only a structural presence check, not PKCS#7, certificate-chain,
    or publisher-signature validation. The writer uses it conservatively:
    changing a genuinely signed PE invalidates its signature, which may make
    applications such as BlueStacks exit.
    """
    import pefile

    pe = pefile.PE(data=bytes(image), fast_load=True)
    try:
        directories = getattr(pe.OPTIONAL_HEADER, 'DATA_DIRECTORY', ())
        declared_count = int(getattr(pe.OPTIONAL_HEADER, 'NumberOfRvaAndSizes',
                                    len(directories)) or 0)
        if declared_count <= 4 or len(directories) <= 4:
            return False
        directory = directories[4]
        offset = int(getattr(directory, 'VirtualAddress', 0) or 0)
        size = int(getattr(directory, 'Size', 0) or 0)
        end = offset + size
        if offset <= 0 or offset & 7 or size < 8 or end < offset or end > len(image):
            return False

        cursor = offset
        while cursor + 8 <= end:
            length = struct.unpack_from('<I', image, cursor)[0]
            revision, certificate_type = struct.unpack_from('<HH', image, cursor + 4)
            if length < 8 or cursor + length > end:
                return False
            if revision == 0x0200 and certificate_type == 0x0002:
                return True
            cursor = (cursor + length + 7) & ~7
        return False
    finally:
        pe.close()


def _clear_readonly(path):
    """Best-effort: drop the Windows READONLY attribute (no-op elsewhere)."""
    if os.name != "nt":
        return
    try:
        mode = os.stat(path).st_mode
        os.chmod(path, mode | stat.S_IWRITE | stat.S_IREAD)
    except OSError:
        pass


def replace_binary_atomic(path, data, backup_path=None, expected_original=None):
    """
    Atomically replace `path` without opening the original for writing.

    If ``expected_original`` is supplied, refuse the commit if the target no
    longer matches the exact image used to build the candidate. The original
    is never renamed aside: an OS lock is a hard refusal, not a reason to
    bypass the lock. Returns the first backup path used.
    """
    backup_path = backup_path or (path + ".bak")
    target_dir = os.path.dirname(os.path.abspath(path)) or "."
    base = os.path.basename(path)
    fd = None
    tmp = None

    _assert_expected(path, expected_original)
    _clear_readonly(path)

    # Create a unique sibling temp file so concurrent IDE instances cannot
    # overwrite each other's candidate images.
    try:
        fd, tmp = __import__('tempfile').mkstemp(
            prefix=f".{base}.nexaresource-", suffix=".tmp", dir=target_dir)
        with os.fdopen(fd, "wb") as fh:
            fd = None
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        if os.name != "nt":
            try:
                os.chmod(tmp, stat.S_IMODE(os.stat(path).st_mode))
            except OSError:
                pass
    except OSError as exc:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp:
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise OSError(f"temporary file not writable in {target_dir}: {exc}") from exc

    # Save the scanned bytes, rather than a potentially raced/newer path.
    try:
        backup_file(path, suffix=".bak", expected_bytes=expected_original)
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise OSError(f"backup failed: {exc} — target left untouched") from exc

    try:
        # Detect an external write between the initial read and the commit.
        _assert_expected(path, expected_original)
        os.replace(tmp, path)
        return backup_path
    except OSError as exc:
        try:
            if tmp and os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise OSError(
            f"cannot atomically replace {base}: {exc} — target was not bypassed or renamed; "
            f"close the target application and retry") from exc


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


def locked_target_error(target, cause):
    """Explain a refused write without staging an unvalidated replacement."""
    name = os.path.basename(target) or target
    detail = f" ({cause})" if cause else ""
    return (f"patch not applied to {name}{detail}; the selected executable remains unchanged. "
            f"Close the target application (for BlueStacks, every HD-Player/BlueStacks process) and retry; "
            f"no reboot replacement was queued")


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


def patch_file(path, file_info, new_content, clear_disk_cache=True):
    """
    Patch a resource inside an on-disk binary (never opens the original for
    writing — uses replace_binary_atomic). Returns (ok, msg, backup_path).
    Independently re-parses the candidate PE/resource pool and checks every
    unrelated resource before commit, then reads the edited entry back from
    disk. This is not an emulator launch test.

    If the Qt-compatible qCompress payload cannot fit the slot, the edit is
    relocated into a mapped PE section via core.pe_relocate instead of being
    refused. QML/JS timestamps and matching embedded/runtime caches are updated
    before the atomic replace, so Qt—not just this editor—loads the source.
    """
    with open(path, "rb") as fh:
        original_image = fh.read()
    if has_authenticode_certificate_table(original_image):
        return False, (f"refusing to patch {os.path.basename(path)}: a structurally plausible "
                       f"Authenticode certificate record is present. This check does not validate "
                       f"the signature; editing a genuinely signed PE may invalidate its "
                       f"publisher signature and make the application exit. Target unchanged."), None
    data = bytearray(original_image)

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
            return pe_relocate.relocate_file(
                path, file_info, new_content, clear_disk_cache=clear_disk_cache)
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

    # Refuse to commit unless an independent PE/resource-tree parse confirms
    # the edited record, all aliases, matching cache invalidations, and every
    # unrelated resource. This is structural/disk validation, not an emulator
    # launch test.
    try:
        from core.pe_relocate import _verify_whole_pool
        _verify_whole_pool(
            bytes(data), original_image, file_info,
            file_info.get('pool_data_rva'), bytes(new_content),
            runtime.get('changed_resources', ()), original_file_info=file_info)
    except Exception as exc:
        return False, f"candidate failed independent PE/resource validation; target unchanged: {exc}", None

    try:
        backup = replace_binary_atomic(path, bytes(data), expected_original=original_image)
    except OSError as exc:
        return False, locked_target_error(path, exc), None

    # verify: read the entry back and compare round-trip
    from core.qt_resources import read_file
    with open(path, "rb") as fh:
        verify_data = fh.read()
    roundtrip = read_file(verify_data, file_info)
    if roundtrip != bytes(new_content):
        # Verification failed — restore the exact pre-call image, not the
        # first-ever .bak (which may predate valid earlier edits). Only replace
        # the candidate bytes this invocation committed; do not stomp an
        # external update that raced with verification.
        try:
            replace_binary_atomic(path, original_image, expected_original=verify_data)
            with open(path, "rb") as fh:
                restored = fh.read()
            if restored != original_image:
                raise OSError("restored image did not verify")
            return False, "patch verification FAILED — pre-write image restored", backup
        except Exception:
            return False, f"patch verification FAILED and restore failed — manual restore needed: {path}.bak", backup

    cache_count = 0
    if runtime.get('source_names') and clear_disk_cache:
        cache_count = qt_resources.clear_source_qml_cache(
            path, runtime['source_names'], runtime.get('identifiers'))
    if runtime.get('source_names'):
        msg += (f" · Qt runtime refreshed: {runtime.get('timestamps', 0)} source timestamp(s), "
                f"{runtime.get('embedded_units', 0)} embedded QML cache(s), "
                f"{runtime.get('raw_units', 0)} raw QV4 unit(s) invalidated, "
                f"{cache_count} disk cache file(s) cleared")
    return True, f"{msg} · backup: {os.path.basename(backup)}", backup

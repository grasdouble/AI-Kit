import ctypes
import os
import sys

from ._registry import ProjectError


CLOSED = {"completed", "closed"}


def require_orca_record(fields):
    if fields.get("Backend") != "orca":
        raise ProjectError("This is not a local Orca Request Record.")


def metadata(path):
    fields = {}
    with path.open(encoding="utf-8") as record:
        for line in record:
            if line.startswith("## "):
                break
            if line.startswith("- "):
                key, separator, value = line[2:].partition(": ")
                if separator:
                    if key in fields:
                        raise ProjectError(f"Duplicate metadata field {key!r} in {path}.")
                    fields[key] = value.strip().strip("`")
    return fields


def reject_symlink(path):
    if path.is_symlink():
        raise ProjectError(f"Refusing a symbolic link in the memory layout: {path}.")


def rename_exclusive(source, destination):
    # POSIX rename can replace an existing empty directory. Use the kernel's no-replace flag.
    if os.name == "nt":
        source.rename(destination)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    old, new = os.fsencode(source), os.fsencode(destination)
    if sys.platform == "darwin":
        result = libc.renamex_np(old, new, ctypes.c_uint(0x00000004))  # RENAME_EXCL
    elif sys.platform == "linux" and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, old, -100, new, ctypes.c_uint(1))  # AT_FDCWD, RENAME_NOREPLACE
    else:
        raise ProjectError("This platform does not provide an atomic no-replace directory move.")
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(source), None, str(destination))

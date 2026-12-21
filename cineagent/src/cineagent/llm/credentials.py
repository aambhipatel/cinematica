"""Windows current-user DPAPI. Only refresh credentials and model metadata persist."""

import ctypes as c
import hashlib
import json
import os
import uuid
from pathlib import Path


class Blob(c.Structure):
    _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]


def _dpapi(data, owner, *, decrypt=False):
    crypt = c.WinDLL("crypt32", use_last_error=True)
    free = c.WinDLL("kernel32").LocalFree
    free.argtypes = [c.c_void_p]
    free.restype = c.c_void_p
    transform = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    # Both description parameters are optional. Forbid interactive prompts.
    transform.argtypes = [
        c.POINTER(Blob),
        c.c_void_p,
        c.POINTER(Blob),
        c.c_void_p,
        c.c_void_p,
        c.c_uint32,
        c.POINTER(Blob),
    ]
    entropy = owner.encode()
    source = Blob(len(data), c.cast(c.c_char_p(data), c.c_void_p))
    binding = Blob(len(entropy), c.cast(c.c_char_p(entropy), c.c_void_p))
    result = Blob()
    if not transform(source, None, binding, None, None, 1, result):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(result.data, result.size)
    finally:
        free(result.data)


def _path(owner):
    root = os.getenv("LOCALAPPDATA")
    if os.name != "nt" or not root or not Path(root).is_absolute():
        raise OSError("Secure storage unavailable")
    name = hashlib.sha256(owner.encode()).hexdigest()
    return Path(root) / "CineAgent" / (name + ".dpapi")


def save(owner, client, subject, refresh, model):
    if not refresh:
        return False
    try:
        path = _path(owner)
        record = {
            "client": client,
            "subject": subject,
            "refresh": refresh,
            "model": model,
        }
        encrypted = _dpapi(json.dumps(record).encode(), owner)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(uuid.uuid4().hex + ".dpapi")
        try:
            tmp.write_bytes(encrypted)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def load(owner):
    try:
        path = _path(owner)
        return json.loads(_dpapi(path.read_bytes(), owner, decrypt=True))
    except (OSError, ValueError):
        return None


def delete(owner):
    _path(owner).unlink(missing_ok=True)

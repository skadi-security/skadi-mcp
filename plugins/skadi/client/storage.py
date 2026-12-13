"""macOS per-user storage, serialized across all installed copies."""

import ctypes as c
import errno
import fcntl
import hashlib
import json
import os
import pwd
import secrets
import stat
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from transport import Refused, require

PRIVATE = "Use a private, owner-only directory (0700) on a local Mac volume with ownership enabled and no extended ACL."
KEYCHAIN = (
    "Unlock the login Keychain and allow Skadi access. No plaintext credential fallback is available."
)
HOME = Path(pwd.getpwuid(os.getuid()).pw_dir)
FLAGS = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY


def digest(*fields):
    return hashlib.sha256(json.dumps(fields, separators=(",", ":")).encode()).hexdigest()


def mac_private(fd):
    # Darwin statfs64: f_flags follows the first 64 bytes through f_type.
    libc = c.CDLL(None, use_errno=True)
    info = c.create_string_buffer(4096)
    if libc.fstatfs(fd, info):
        return False
    flags = c.c_uint32.from_buffer(info, 64).value
    if not flags & 0x1000 or flags & 0x200000:  # MNT_LOCAL, MNT_IGNORE_OWNERSHIP
        return False
    libc.acl_get_fd_np.restype = c.c_void_p
    acl = libc.acl_get_fd_np(fd, 0x100)
    if acl:
        libc.acl_free(c.c_void_p(acl))
        return False
    return c.get_errno() == errno.ENOENT


@contextmanager
def private_directory(path, *, create=False):
    require(
        sys.platform == "darwin" and os.getuid() == os.geteuid() != 0,
        "unsupported",
        "Use macOS with a non-root login and Keychain access.",
    )
    require(
        path.is_absolute() and path != HOME and HOME in path.parents and ".." not in path.parts,
        "unsafe_directory",
        PRIVATE,
    )
    fd = os.open("/", FLAGS)
    try:
        for index, part in enumerate(path.parts[1:], 1):
            if create and index == len(path.parts) - 1:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            info = os.fstat(fd)
            if index >= len(HOME.parts) and not create:
                require(
                    not info.st_flags & stat.UF_HIDDEN and mac_private(fd), "unsafe_directory", PRIVATE
                )
            require(
                info.st_uid in (os.getuid(), 0)
                and (not info.st_mode & 0o022 or (info.st_uid == 0 and info.st_mode & stat.S_ISVTX)),
                "unsafe_directory",
                PRIVATE,
            )
        require(
            info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700 and mac_private(fd),
            "unsafe_directory",
            PRIVATE,
        )
        yield fd
    finally:
        os.close(fd)


class Keychain:
    """Use Security.framework directly. Never put a credential in argv."""

    def __init__(self, resource):
        self.security = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
        self.cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.account = digest(os.getuid(), resource).encode()
        self.service = b"ai.skadi.mcp.local"

    @staticmethod
    def check(status):
        require(status == 0, "keychain_unavailable", KEYCHAIN)

    @contextmanager
    def item(self):
        pointer, length, ref = c.c_void_p(), c.c_uint32(), c.c_void_p()
        status = self.security.SecKeychainFindGenericPassword(
            None,
            len(self.service),
            self.service,
            len(self.account),
            self.account,
            c.byref(length),
            c.byref(pointer),
            c.byref(ref),
        )
        if status == -25300:  # errSecItemNotFound
            yield None, None
            return
        self.check(status)
        try:
            yield ref, json.loads(c.string_at(pointer, length.value))
        finally:
            self.security.SecKeychainItemFreeContent(None, pointer)
            self.cf.CFRelease(ref)

    def get(self):
        with self.item() as (_, value):
            return value

    def set(self, value):
        with self.item() as (ref, _):
            if value is None:
                if ref:
                    self.check(self.security.SecKeychainItemDelete(ref))
                return
            data = json.dumps(value).encode()
            if ref:
                self.check(
                    self.security.SecKeychainItemModifyAttributesAndData(ref, None, len(data), data)
                )
            else:
                self.check(
                    self.security.SecKeychainAddGenericPassword(
                        None,
                        len(self.service),
                        self.service,
                        len(self.account),
                        self.account,
                        len(data),
                        data,
                        None,
                    )
                )


class Records:
    """Owner-private non-credential records. All callers hold the directory lock."""

    def __init__(self, fd):
        self.fd = fd

    def get(self, name, default=None):
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        except FileNotFoundError:
            return default
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(fd)
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and info.st_uid == os.getuid()
                and not info.st_mode & 0o077
                and info.st_size < 16384
                and mac_private(fd),
                "unsafe_state",
                PRIVATE,
            )
            return json.load(source)

    def put(self, name, value):
        temp = secrets.token_hex(20)
        fd = os.open(temp, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600, dir_fd=self.fd)
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(value, file)
                file.flush()
                os.fsync(fd)
            os.replace(temp, name, src_dir_fd=self.fd, dst_dir_fd=self.fd)
        except Exception:
            os.unlink(temp, dir_fd=self.fd)
            raise
        os.fsync(self.fd)

    @contextmanager
    def snapshot(self):
        # Never write evidence through a named file, even briefly. Use the
        # locked private directory descriptor, independent of TMPDIR.
        temp = secrets.token_hex(20)
        fd = os.open(temp, os.O_RDWR | os.O_EXCL | os.O_CREAT, 0o600, dir_fd=self.fd)
        with os.fdopen(fd, "w+b") as file:
            os.unlink(temp, dir_fd=self.fd)
            info = os.fstat(fd)
            require(
                info.st_nlink == 0 and not info.st_mode & 0o077 and mac_private(fd),
                "unsafe_state",
                PRIVATE,
            )
            yield file


@contextmanager
def locked():
    try:
        with private_directory(HOME / ".skadi-mcp", create=True) as fd:
            deadline = time.monotonic() + 3
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    require(
                        time.monotonic() < deadline,
                        "busy",
                        "Another Skadi call is active. Retry unchanged shortly.",
                    )
                    time.sleep(0.05)
            yield Records(fd)
    except (OSError, ValueError) as error:
        if isinstance(error, OSError) and error.errno in (errno.ENOSPC, errno.EDQUOT):
            raise Refused(
                "storage_full", "Free local disk space and retry with the same arguments."
            ) from None
        raise Refused(
            "storage_unavailable", "Check ~/.skadi-mcp and roots.json permissions. " + PRIVATE
        ) from None

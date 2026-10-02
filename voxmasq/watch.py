"""Change notification for a folder of files through Linux inotify."""

import asyncio
import contextlib
import ctypes
import os
import struct

CLOSE_WRITE = 0x8
MOVED_FROM = 0x40
MOVED_TO = 0x80
CREATE = 0x100
DELETE = 0x200
OVERFLOW = 0x4000
ONLYDIR = 0x1000000
EVENT = struct.Struct("iIII")

_libc = ctypes.CDLL(None, use_errno=True)
_libc.inotify_add_watch.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32]


def _check(result):
    if result < 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error))
    return result


class Inotify:
    """Queues `(watch, mask, name)` for each event of the watched directories."""

    def __init__(self):
        self.fd = _check(_libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC))
        self.events = asyncio.Queue()
        self.loop = asyncio.get_running_loop()
        self.loop.add_reader(self.fd, self._read)

    def add_watch(self, path, mask):
        return _check(_libc.inotify_add_watch(self.fd, os.fsencode(path), mask))

    def rm_watch(self, watch):
        _check(_libc.inotify_rm_watch(self.fd, watch))

    def _read(self):
        try:
            data = os.read(self.fd, 65536)
        except BlockingIOError:
            return
        offset = 0
        while offset < len(data):
            watch, mask, _, size = EVENT.unpack_from(data, offset)
            offset += EVENT.size
            name = data[offset : offset + size].rstrip(b"\0")
            offset += size
            self.events.put_nowait((watch, mask, os.fsdecode(name)))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.loop.remove_reader(self.fd)
        os.close(self.fd)


async def changes(folder, suffix, settle=0.1):
    """Yield once the watches are in place, then after files ending in `suffix`
    change in `folder` and writes settle.

    Hidden files are ignored. The folder may be created, removed, or replaced
    while watched; its parent must exist. Failures to watch other than a
    missing folder are raised.
    """
    with Inotify() as inotify:
        parent = inotify.add_watch(folder.parent, CREATE | DELETE | MOVED_FROM | MOVED_TO | ONLYDIR)
        files = None

        def rewatch():
            nonlocal files
            if files is not None:
                with contextlib.suppress(OSError):
                    inotify.rm_watch(files)
            files = None
            with contextlib.suppress(FileNotFoundError, NotADirectoryError):
                files = inotify.add_watch(
                    folder, CLOSE_WRITE | CREATE | DELETE | MOVED_FROM | MOVED_TO | ONLYDIR
                )

        def relevant(watch, mask, name):
            # After an overflow, events about the folder itself may be lost.
            if (watch == parent and name == folder.name) or mask & OVERFLOW:
                rewatch()
                return True
            visible = not name.startswith(".") and name.endswith(suffix)
            return watch == files and visible

        rewatch()
        # Catch changes made before the watches existed.
        yield
        while True:
            if not relevant(*await inotify.events.get()):
                continue
            # Editors save in several steps; wait until they are done.
            with contextlib.suppress(TimeoutError):
                while True:
                    async with asyncio.timeout(settle):
                        event = await inotify.events.get()
                    relevant(*event)
            yield

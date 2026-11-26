import asyncio
import contextlib
import fcntl
import os

from .config import runtime_dir

# Set by the AppImage's runtime and launcher, never wanted by another program.
APPIMAGE_VARIABLES = ("APPDIR", "APPIMAGE", "ARGV0", "OWD", "VOXMASQ_APPDIR", "VOXMASQ_LAUNCHER")


def _inside(path, roots):
    if not path.startswith("/"):
        return False
    resolved = os.path.realpath(path)
    return any(
        candidate == root or candidate.startswith(root.rstrip("/") + "/")
        for candidate in (os.path.normpath(path), resolved)
        for root in roots
    )


def host_environment(env=None):
    """The environment for a subprocess, without what the AppImage set for itself.

    Inside the AppImage, the launcher points PYTHONHOME, GI_TYPELIB_PATH,
    XDG_DATA_DIRS, and similar variables into its runtime for Voxmasq's own
    Python and GTK. Programs from the host, such as pi, Claude Code, Codex, and
    systemctl, break with them, and the AppImage's own helpers set them up again
    from their launchers. Each variable loses the entries inside the runtime, and
    goes when nothing else is left. Outside the AppImage this is a copy of the
    environment.
    """
    env = dict(os.environ if env is None else env)
    roots = {
        os.path.realpath(value) if kind else os.path.normpath(value)
        for name in ("VOXMASQ_APPDIR", "APPDIR")
        if (value := env.get(name, "")).startswith("/")
        for kind in (False, True)
    }
    if "VOXMASQ_APPDIR" not in env or not roots:
        return env
    for name in APPIMAGE_VARIABLES:
        env.pop(name, None)
    for name, value in list(env.items()):
        entries = value.split(":")
        kept = [entry for entry in entries if not _inside(entry, roots)]
        if len(kept) == len(entries):
            continue
        if any(kept):
            env[name] = ":".join(entry for entry in kept if entry)
        else:
            del env[name]
    return env


async def terminate(process):
    if process and process.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
        try:
            await asyncio.wait_for(process.wait(), 3)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()


@contextlib.contextmanager
def instance_lock():
    directory = runtime_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    with (directory / "instance.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(
                "Voxmasq is already running; use its recording controls or shut it down"
            ) from None
        yield

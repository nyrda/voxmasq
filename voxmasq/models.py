"""Qwen3-ASR models for qwen-local: the pinned catalog, where models are stored,
and their download, verification, and removal.

The CLI and the settings app call this module in-process, whether or not the
daemon runs. A model is a folder named as the qwen-local `model` setting,
`1.7b` or `0.6b`, holding its decoder GGUF and its `mmproj-*` encoder GGUF.

A download assembles the hidden folder `.NAME.download` beside the model's
folder. Each file streams into `FILE.part`, resuming with an HTTP range request
when the part exists, and is renamed to `FILE` once its SHA-256 matches. When
every file matched, the folder is renamed to `NAME`. A model folder is
therefore complete and verified, and an interrupted download leaves only the
hidden folder, which the next download resumes. Removal renames the model's
folder away before deleting it. Every operation on a model holds the lock
`.NAME.lock`, so two processes cannot download or remove the same model at
once. The daemon watches the models folder for the renames and ignores the
hidden names.
"""

import asyncio
import contextlib
import fcntl
import hashlib
import http.client
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import __version__

# Bytes per read: small enough that progress and cancellation stay responsive
# on slow connections.
CHUNK = 128 * 1024
# Seconds a connection may stall before the download fails.
TIMEOUT = 30
# Free space left over after a download, so it never fills the disk.
RESERVE = 100 * 1000 * 1000
# Seconds between progress events.
INTERVAL = 0.1


@dataclass(frozen=True)
class File:
    name: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Model:
    name: str
    label: str
    # Which of the two it is, as the settings app says it: "Large model".
    kind: str
    repo: str
    revision: str
    files: tuple

    @property
    def size(self):
        return sum(file.size for file in self.files)

    def url(self, file):
        # HF_ENDPOINT names a Hugging Face mirror, as in Hugging Face's own tools.
        endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
        return f"{endpoint}/{self.repo}/resolve/{self.revision}/{file.name}"


# Named as the qwen-local `model` setting, at pinned revisions.
MODELS = {
    model.name: model
    for model in (
        Model(
            "1.7b",
            "Qwen3-ASR 1.7B",
            "Large model",
            "ggml-org/Qwen3-ASR-1.7B-GGUF",
            "36a678687ba7d07a74ca70ccb0e36902e005fb80",
            (
                File(
                    "Qwen3-ASR-1.7B-Q8_0.gguf",
                    2165034944,
                    "58e22d0532d4eacaf034cfac17a6fed159f37c41390c710186783be439d1fc57",
                ),
                File(
                    "mmproj-Qwen3-ASR-1.7B-bf16.gguf",
                    641773984,
                    "8882e9ddab3186f9aa71b1417c847177913e1466655ac944cf86e9b846735d62",
                ),
            ),
        ),
        Model(
            "0.6b",
            "Qwen3-ASR 0.6B",
            "Small model",
            "ggml-org/Qwen3-ASR-0.6B-GGUF",
            "928ab958557df9aa2ef1c93e0e83c7ad0933fae2",
            (
                File(
                    "Qwen3-ASR-0.6B-Q8_0.gguf",
                    804749248,
                    "bca259818b50ca7c4c05e9bdb35a5dc04fa039653a6d6f3f0f331f96f6aa1971",
                ),
                File(
                    "mmproj-Qwen3-ASR-0.6B-bf16.gguf",
                    378575520,
                    "dae36c855f9a82a8916bea2238b24bda69a39d8da8b2f46dee7c103775656039",
                ),
            ),
        ),
    )
}


@dataclass(frozen=True)
class Choice:
    """A setup offered to users, as qwen-local's `model` and `device` settings."""

    id: str
    label: str
    description: str
    model: str
    device: str

    @property
    def settings(self):
        return {"model": self.model, "device": self.device}

    @property
    def size(self):
        return MODELS[self.model].size


# The two small choices share one download.
CHOICES = (
    Choice(
        "large-gpu",
        "Qwen3-ASR 1.7B on the GPU",
        "The large model, for a GPU with 3 GB of free memory",
        "1.7b",
        "gpu",
    ),
    Choice(
        "small-gpu",
        "Qwen3-ASR 0.6B on the GPU",
        "The small model, for a GPU with 1.5 GB of free memory",
        "0.6b",
        "gpu",
    ),
    Choice(
        "small-cpu",
        "Qwen3-ASR 0.6B on the CPU",
        "The small model on the processor, for computers without a fitting GPU",
        "0.6b",
        "cpu",
    ),
)


@dataclass(frozen=True)
class Progress:
    """A download's or check's progress over the whole model.

    `phase` is "checking" while a partial or installed file is hashed, and
    "downloading" while bytes arrive. `done` and `total` count bytes of all of
    the model's files, and `file` names the file being worked on."""

    model: str
    phase: str
    file: str
    done: int
    total: int


class ModelError(Exception):
    """A failed model operation. `code` names the kind for scripts and the GUI."""

    code = "error"


class Busy(ModelError):
    code = "busy"


class Cancelled(ModelError):
    code = "cancelled"


class ChecksumMismatch(ModelError):
    code = "checksum"


class NotEnoughSpace(ModelError):
    code = "space"

    def __init__(self, message, needed, available):
        super().__init__(message)
        self.needed, self.available = needed, available


class DownloadFailed(ModelError):
    code = "network"


class InUse(ModelError):
    code = "in-use"


class NotInstalled(ModelError):
    code = "not-installed"


def root():
    """The folder that holds one folder per installed model.

    `$XDG_DATA_HOME/voxmasq/models`, `~/.local/share/voxmasq/models` by default.
    VOXMASQ_QWEN_MODELS replaces it, for development and tests."""
    if folder := os.environ.get("VOXMASQ_QWEN_MODELS"):
        return Path(folder)
    data = os.environ.get("XDG_DATA_HOME", "")
    # The XDG specification ignores a relative path.
    base = Path(data) if os.path.isabs(data) else Path.home() / ".local" / "share"
    return base / "voxmasq" / "models"


def path(name):
    """The folder of model `name`, whether or not it is installed."""
    return root() / name


def installed():
    """The names of the installed models, in catalog order."""
    return [name for name in MODELS if path(name).is_dir()]


def size_text(size):
    """A byte count for people, in decimal units like file managers."""
    if size >= 10**9:
        return f"{size / 10**9:.1f} GB"
    return f"{size / 10**6:.0f} MB"


def download_hint(name):
    return f"run `voxmasq model download {name}`"


def preferred(device, names):
    """The model `auto` picks for `device` among `names`: 1.7B on a GPU when it is
    there, else what is installed, and 0.6B on the CPU, where 1.7B lags behind
    speech, or None."""
    if device == "cpu":
        return "0.6b" if "0.6b" in names else None
    return "1.7b" if "1.7b" in names else (names[0] if names else None)


def users(config):
    """The installed models `config` may load: qwen-local's `model`, or with `auto`
    every model that auto may pick on its `device`, without asking for a GPU."""
    if config.backend != "qwen-local":
        return []
    options = config.options("qwen-local")
    model, device = options.get("model", "auto"), options.get("device", "auto")
    have = installed()
    if model != "auto":
        wanted = {model}
    else:
        # With device auto, either the GPU's pick or the CPU's when there is no GPU.
        wanted = {preferred(d, have) for d in ("gpu", "cpu") if device in {"auto", d}}
    return [name for name in have if name in wanted]


def choice_for(options):
    """The choice that qwen-local `options` hold, or None, such as with auto."""
    for choice in CHOICES:
        if options.get("model") == choice.model and options.get("device") == choice.device:
            return choice
    return None


def _staging(name):
    return root() / f".{name}.download"


def _downloaded(name):
    """Bytes of model `name` on disk: all of it when installed, else what a
    previous download left."""
    model = MODELS[name]
    if path(name).is_dir():
        return model.size
    staging = _staging(name)
    total = 0
    for file in model.files:
        with contextlib.suppress(FileNotFoundError):
            if (staging / file.name).is_file():
                total += file.size
            else:
                total += min((staging / f"{file.name}.part").stat().st_size, file.size)
    return total


def status(name, config=None):
    """What the settings app and `voxmasq model list` show about a model."""
    model = MODELS[name]
    return {
        "name": name,
        "label": model.label,
        "size": model.size,
        "installed": path(name).is_dir(),
        "downloaded": _downloaded(name),
        "in_use": config is not None and name in users(config),
        "path": str(path(name)),
    }


def choices(config=None):
    """The choices with their download size, whether their model is installed,
    and whether `config` holds them."""
    options = config.options("qwen-local") if config is not None else {}
    selected = choice_for(options)
    have = installed()
    return [
        {
            "id": choice.id,
            "label": choice.label,
            "description": choice.description,
            "model": choice.model,
            "device": choice.device,
            "size": choice.size,
            "installed": choice.model in have,
            "selected": config is not None
            and config.backend == "qwen-local"
            and choice == selected,
        }
        for choice in CHOICES
    ]


@contextlib.contextmanager
def _lock(name):
    folder = root()
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / f".{name}.lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy(
                f"{MODELS[name].label} is being downloaded, checked, or removed by another "
                "Voxmasq process; wait for it to finish"
            ) from None
        # Leftovers of a removal that was interrupted.
        for trash in folder.glob(f".{name}.removing-*"):
            _delete(trash)
        yield


def _delete(folder):
    if folder.is_symlink() or not folder.is_dir():
        folder.unlink(missing_ok=True)
    else:
        shutil.rmtree(folder)


def _sync(folder):
    descriptor = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class _Reporter:
    """Sends progress events, at most one per INTERVAL unless forced."""

    def __init__(self, model, callback):
        self.model, self.callback, self.last = model, callback, 0.0

    def __call__(self, phase, file, done, force=False):
        if self.callback is None:
            return
        now = time.monotonic()
        if force or now - self.last >= INTERVAL:
            self.last = now
            self.callback(Progress(self.model.name, phase, file.name, done, self.model.size))


def _hash(file_path, digest, file, base, report, cancel):
    """Add the bytes of `file_path` to `digest`, reporting them as checked."""
    done = 0
    with open(file_path, "rb") as source:
        while block := source.read(1 << 20):
            if cancel.is_set():
                raise Cancelled("Cancelled")
            digest.update(block)
            done += len(block)
            report("checking", file, base + done)
    return done


def _open(url, offset):
    headers = {"User-Agent": f"voxmasq/{__version__}"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
    # urlopen follows redirects, keeping the range, and takes proxies from
    # http_proxy, https_proxy, and no_proxy.
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=TIMEOUT)


def _failed(file, error):
    if isinstance(error, urllib.error.HTTPError):
        reason = f"HTTP {error.code}"
    elif isinstance(error, urllib.error.URLError):
        reason = error.reason
    else:
        reason = error
    return DownloadFailed(f"Downloading {file.name} failed: {reason}. Run it again to resume")


def _fetch(model, file, staging, base, report, cancel):
    """Download one file into `staging`, resuming its part, and verify it."""
    part = staging / f"{file.name}.part"
    digest = hashlib.sha256()
    offset = part.stat().st_size if part.exists() else 0
    if offset > file.size:
        part.unlink()
        offset = 0
    if offset:
        report("checking", file, base, force=True)
        _hash(part, digest, file, base, report, cancel)
    report("downloading", file, base + offset, force=True)
    with open(part, "ab") as out:
        if offset < file.size:
            try:
                response = _open(model.url(file), offset)
            except (urllib.error.URLError, http.client.HTTPException, OSError) as error:
                raise _failed(file, error) from None
            with response:
                if offset and response.status != 206:
                    # The server sent the whole file instead of the rest.
                    out.truncate(0)
                    digest, offset = hashlib.sha256(), 0
                elif offset and not response.headers.get("Content-Range", "").startswith(
                    f"bytes {offset}-"
                ):
                    raise DownloadFailed(
                        f"Downloading {file.name} failed: the server sent another range. "
                        "Run it again to resume"
                    )
                while offset < file.size:
                    if cancel.is_set():
                        raise Cancelled("Cancelled")
                    try:
                        # One receive at most, so a trickling server cannot hold
                        # off cancellation for longer than TIMEOUT.
                        block = response.read1(min(CHUNK, file.size - offset))
                    except (http.client.HTTPException, OSError) as error:
                        raise _failed(file, error) from None
                    if not block:
                        raise DownloadFailed(
                            f"Downloading {file.name} failed: the connection closed early. "
                            "Run it again to resume"
                        )
                    out.write(block)
                    digest.update(block)
                    offset += len(block)
                    report("downloading", file, base + offset)
        out.flush()
        os.fsync(out.fileno())
    if digest.hexdigest() != file.sha256:
        part.unlink()
        raise ChecksumMismatch(
            f"{file.name} does not match its SHA-256 checksum, so it was deleted. "
            "Run the download again to fetch it anew"
        )
    os.rename(part, staging / file.name)
    report("downloading", file, base + file.size, force=True)


def download(name, *, progress=None, cancel=None):
    """Download, verify, and install model `name`, and return its folder.

    It blocks, so run it in a thread, or use `download_async`. `progress` gets
    Progress events on that thread, at most ten per second and whenever a
    file's phase starts. Setting the `cancel` threading.Event stops the
    download within one read, or TIMEOUT seconds on a stalled connection, and
    raises Cancelled. A cancelled or failed download keeps what it fetched,
    and the next call resumes it. An installed model returns at once.

    Raises Busy, Cancelled, ChecksumMismatch, NotEnoughSpace, or
    DownloadFailed, all ModelError, or OSError when writing fails."""
    model = MODELS[name]
    target = path(name)
    if target.is_dir():
        return target
    cancel = cancel or threading.Event()
    with _lock(name):
        if target.is_dir():
            return target
        staging = _staging(name)
        staging.mkdir(exist_ok=True)
        have = _downloaded(name)
        needed = model.size - have
        available = shutil.disk_usage(staging).free
        if needed + RESERVE > available:
            raise NotEnoughSpace(
                f"{model.label} needs {size_text(needed + RESERVE)} free in {root()}, "
                f"which has {size_text(available)}",
                needed + RESERVE,
                available,
            )
        report = _Reporter(model, progress)
        base = 0
        for file in model.files:
            if not (staging / file.name).is_file():
                _fetch(model, file, staging, base, report, cancel)
            base += file.size
        _sync(staging)
        os.rename(staging, target)
        _sync(root())
    return target


def verify(name, *, progress=None, cancel=None):
    """Hash an installed model's files again and return the names of those that
    are missing or do not match. Blocks and reports like `download`.

    Raises NotInstalled, Busy, or Cancelled."""
    model = MODELS[name]
    target = path(name)
    if not target.is_dir():
        raise NotInstalled(f"{model.label} is not installed; {download_hint(name)}")
    cancel = cancel or threading.Event()
    report = _Reporter(model, progress)
    bad = []
    with _lock(name):
        base = 0
        for file in model.files:
            report("checking", file, base, force=True)
            file_path = target / file.name
            if not file_path.is_file() or file_path.stat().st_size != file.size:
                bad.append(file.name)
            else:
                digest = hashlib.sha256()
                _hash(file_path, digest, file, base, report, cancel)
                if digest.hexdigest() != file.sha256:
                    bad.append(file.name)
            base += file.size
    return bad


def remove(name, *, config=None, force=False):
    """Delete model `name` and any partial download of it, and return whether
    there was anything to delete.

    Raises InUse when `config` may load the model, unless `force`, and Busy
    while another process downloads, checks, or removes it."""
    model = MODELS[name]
    with _lock(name):
        # Under the lock, so a download finishing meanwhile counts.
        if not force and config is not None and name in users(config):
            options = config.options("qwen-local")
            raise InUse(
                f"qwen-local uses {model.label} with model {options['model']} and device "
                f"{options['device']}. Switch first with `voxmasq model use SETUP` or to "
                "another backend, or remove it anyway with --force"
            )
        found = False
        target = path(name)
        if target.is_dir() or target.is_symlink():
            # Renamed first, so the model disappears at once and whole.
            trash = root() / f".{name}.removing-{uuid.uuid4().hex}"
            os.rename(target, trash)
            _delete(trash)
            found = True
        staging = _staging(name)
        if staging.exists():
            _delete(staging)
            found = True
    return found


async def _threaded(function, name, progress):
    loop = asyncio.get_running_loop()
    cancel = threading.Event()

    def report(event):
        loop.call_soon_threadsafe(progress, event)

    work = asyncio.ensure_future(
        asyncio.to_thread(function, name, progress=report if progress else None, cancel=cancel)
    )
    try:
        # Unlike awaiting it, waiting leaves the thread's task alone when cancelled.
        await asyncio.wait([work])
    except asyncio.CancelledError:
        # The thread cannot be killed: stop it, and wait so the lock is free after,
        # also through further cancellation.
        cancel.set()
        while not work.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.wait([work])
        work.exception()
        raise
    return work.result()


async def download_async(name, *, progress=None):
    """`download` in a thread, for asyncio callers. `progress` runs on the event
    loop. Cancelling the awaiting task cancels the download, waits for it to
    stop, and keeps what it fetched."""
    return await _threaded(download, name, progress)


async def verify_async(name, *, progress=None):
    """`verify` in a thread, for asyncio callers, cancelled like `download_async`."""
    return await _threaded(verify, name, progress)

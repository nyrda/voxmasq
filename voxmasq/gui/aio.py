"""asyncio on GLib's main loop for the settings app.

The application installs PyGObject's GLibEventLoopPolicy before it runs, so
GTK's main loop is asyncio's running loop and signal handlers can start tasks.
Work that blocks, file IO and subprocess waits included, goes through
`blocking`, which runs it in a thread. Tasks started with `spawn` are kept until
they finish, report their failure, and are cancelled together at shutdown.
"""

import asyncio
import contextlib
import logging
import warnings

log = logging.getLogger("voxmasq.gui")
_tasks = set()


def install():
    """Make GLib's main loop asyncio's loop, before the application runs."""
    from gi.events import GLibEventLoopPolicy

    with warnings.catch_warnings():
        # Python 3.14 deprecates policies; PyGObject has no other way yet.
        warnings.simplefilter("ignore", DeprecationWarning)
        asyncio.set_event_loop_policy(GLibEventLoopPolicy())


def spawn(coroutine, on_error=None):
    """Run `coroutine` as a task. A failure goes to `on_error`, or is logged."""
    task = asyncio.get_event_loop().create_task(coroutine)
    _tasks.add(task)

    def done(task):
        _tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if error is None:
            return
        if on_error is not None:
            on_error(error)
        else:
            log.error("Task failed", exc_info=error)

    task.add_done_callback(done)
    return task


async def blocking(function, *args, **kwargs):
    """Run a blocking call in a thread, so the main loop never waits for it."""
    return await asyncio.to_thread(function, *args, **kwargs)


async def shutdown():
    """Cancel every task and wait for them, so downloads stop and keep their parts."""
    current = asyncio.current_task()
    tasks = [task for task in _tasks if not task.done() and task is not current]
    for task in tasks:
        task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.gather(*tasks, return_exceptions=True)


def message(error):
    """A failure as one line for people."""
    text = str(error).strip() or type(error).__name__
    return text.splitlines()[0]

"""Resource policy for the shared domestic worker. No privileged helper or host-wide writes."""
import contextlib
import contextvars
import logging
import os
import threading
import time
from pathlib import Path

from media import Failure

MIB = 1024 * 1024
RESERVE = 160
MAX_MEDIA = 192
HEAVY = 64
CLI_COST = 112
WAIT_LIMIT = 90
HELD = '{"holding":true}'
_job = contextvars.ContextVar("media_job", default=None)
_guard = None


def enabled():
    return _guard is not None


def sample():
    try:
        available = next(line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines()
                         if line.startswith('MemAvailable:'))
        full = next(line.split()[1] for line in Path('/proc/pressure/memory').read_text().splitlines()
                    if line.startswith('full avg10='))
        return int(available) // 1024, float(full.split('=')[1])
    except (OSError, StopIteration, IndexError, ValueError) as exc:
        raise Failure('busy', 503) from exc


class Pressure:
    """Use hysteresis after a pressure event, even across consecutive jobs."""
    def __init__(self):
        self.paused = False
        self.stable = self.quiet = self.stalled = self.last = None

    def observe(self, free, full, now, *, running=False):
        if self.last is not None and now - self.last > 2:
            self.stable = self.quiet = self.stalled = None
        self.last = now
        # An admitted process is expected to use its budget. Only an emergency
        # while running or a low *idle* reading should latch the recovery delay.
        if free < (RESERVE if running else 256) or full >= 1:
            self.paused = True
        if full < 1:
            self.stalled = None
        elif self.stalled is None:
            self.stalled = now
        if free < 300 or full >= 0.5:
            self.stable = None
        elif self.stable is None:
            self.stable = now
        elif now - self.stable >= 30:
            self.paused = False
        # Some hosts settle below 300 MiB even when idle. Require a longer
        # quiet period there, then still charge the full estimate and reserve.
        # A few KiB below 256 MiB must not restart a full quiet window.
        # Observe down to 240 MiB but never resume below the admission threshold.
        if free < 240 or full >= 0.2:
            self.quiet = None
        elif self.quiet is None:
            self.quiet = now
        elif free >= 256 and now - self.quiet >= 45:
            self.paused = False

    def admit(self, free, full, cost, now):
        self.observe(free, full, now)
        return (free >= RESERVE + cost and full < 1 and cost <= MAX_MEDIA
                and (cost < HEAVY or not self.paused))

    def abort(self, free, full, now):
        self.observe(free, full, now, running=True)
        return free < RESERVE or (self.stalled is not None and now - self.stalled >= 3)


class Interrupted(Exception):
    """Host pressure interrupted this invocation. The source is still in staging."""


class Group:
    """One fresh cgroup per command, including detached CLI descendants."""
    def __init__(self, root):
        self.path = root / 'media'
        self.pressure = Pressure()
        self.slot = threading.Lock()

    def configure(self, limit):
        for name, value in [('memory.max', limit * MIB), ('memory.high', min(144, limit - 4) * MIB),
                            ('memory.swap.max', 0), ('memory.oom.group', 1)]:
            control = self.path / name
            control.write_text(str(value))
            if int(control.read_text()) != value:
                raise OSError('invalid memory controller limit')

    def wrap(self, args):
        # The shell migrates itself BEFORE exec. No preexec_fn in the threaded worker.
        # Values in argv are never interpreted as shell code.
        return ['/bin/sh', '-c', 'echo $$ > "$1" || exit 125; shift; exec "$@"',
                'media', str(self.path / 'cgroup.procs'), *args]

    def kill(self):
        (self.path / 'cgroup.kill').write_text('1')

    def check(self):
        if self.pressure.abort(*sample(), time.monotonic()):
            raise Interrupted()

    def cleanup(self):
        # Killing the cgroup also reaches tools that created a new session or process group.
        self.kill()
        for _ in range(100):
            if 'populated 1' not in (self.path / 'cgroup.events').read_text():
                self.path.rmdir()
                return
            time.sleep(0.02)
        raise OSError('media cgroup still populated')

    def run(self, limit, execute):
        self.path.mkdir()
        try:
            self.configure(limit)
            try:
                return execute(self)
            finally:
                events = dict(row.split() for row in (self.path / 'memory.events').read_text().splitlines())
                # The kernel deletes these counters with the group. Keep aggregate
                # measurements in the worker journal, never arguments or URLs.
                peak = int((self.path / 'memory.peak').read_text())
                if peak >= 32 * MIB or int(events['high']):
                    print(f"media peak_kib={peak // 1024} limit_mib={limit} high={events['high']} "
                          f"oom_kill={events['oom_kill']}", flush=True)
                if int(events['oom_kill']):
                    logging.warning('Media child exceeded its %s MiB limit', limit)
                    raise Failure('busy', 503)
        finally:
            self.cleanup()


def initialize():
    """Called under the worker lock, before recovery or any claims. Fail closed."""
    global _guard
    if os.environ.get('CAPTAE_MEDIA_GUARD') != '1':
        return
    path = Path('/proc/self/cgroup').read_text().strip()
    if not path.startswith('0::/') or not path.endswith('.service/manager'):
        raise RuntimeError('Expected a delegated systemd worker subgroup')
    root = (Path('/sys/fs/cgroup') / path[4:]).parent
    (root / 'cgroup.subtree_control').write_text('+memory')
    group = Group(root)
    sample()
    group.run(48, lambda _: None)
    _guard = group


class Job:
    def __init__(self, store, row):
        self.store, self.row = store, row
        self.remaining = WAIT_LIMIT
        self.retries = 1
        self.preview = False
        # A cold FFmpeg launch can keep PSI avg10 above 1 for 12 seconds.
        # Share the allowance across the album, never reset it for each file.
        self.preview_wait = 25

    def wait(self, waiting, recovering):
        if self.remaining <= 0 or (self.preview and self.preview_wait <= 0):
            raise Failure('busy', 503)
        if not waiting:
            self.store.hold(self.row, True)
        start = time.monotonic()
        time.sleep(0.5)
        elapsed = time.monotonic() - start
        self.remaining -= elapsed
        if self.preview and not recovering:
            self.preview_wait -= elapsed

    @contextlib.contextmanager
    def acquire(self, group, cost):
        waiting = False
        acquired = False
        try:
            while True:
                recovering = False
                if group.slot.acquire(blocking=False):
                    acquired = True
                    free, full = sample()
                    if group.pressure.admit(free, full, cost, time.monotonic()):
                        break
                    # A safe sample still needs 30 or 45 s of confirmation.
                    # Charge that time to the job, not to its shorter allowance
                    # for unavailable memory, pressure or contention.
                    recovering = (group.pressure.paused and free >= max(256, RESERVE + cost)
                                  and (group.pressure.quiet is not None or group.pressure.stable is not None))
                    group.slot.release()
                    acquired = False
                self.wait(waiting, recovering)
                waiting = True
            if waiting:
                self.store.hold(self.row, False)
                waiting = False
            yield min(MAX_MEDIA, free - RESERVE)
        finally:
            if acquired:
                group.slot.release()
            if waiting:
                self.store.hold(self.row, False)


@contextlib.contextmanager
def job(store, row):
    token = _job.set(Job(store, row))
    try:
        yield
    finally:
        _job.reset(token)


@contextlib.contextmanager
def previews():
    task = _job.get()
    if task:
        task.preview = True
    try:
        yield
    finally:
        if task:
            task.preview = False


def observe_idle():
    # The scheduler already polls empty lanes. Count that time towards recovery
    # without ever sampling a running command as an idle host.
    group = _guard
    if not group or not group.pressure.paused or not group.slot.acquire(blocking=False):
        return
    try:
        now = time.monotonic()
        last = group.pressure.last
        if last is None or now - last >= 1:
            group.pressure.observe(*sample(), now)
    except Failure:
        pass  # Missing samples cannot clear the pause.
    finally:
        group.slot.release()


def prefer_lightweight(cost=CLI_COST):
    if not enabled():
        return False
    try:
        free, full = sample()
        return (_guard.slot.locked() or _guard.pressure.paused or full >= 1 or
                free < max(256, RESERVE + cost))
    except Failure:
        return True


def preview_expired():
    task = _job.get()
    return task is not None and task.preview_wait <= 0


def run(cost, execute):
    if not enabled():
        return execute(None)
    task = _job.get()
    if task is None:
        raise Failure('busy', 503)
    while True:
        try:
            with task.acquire(_guard, cost) as limit:
                return _guard.run(limit, execute)
        except Interrupted:
            logging.warning('Host under pressure, pausing media operation')
            if task.preview or not task.retries:
                raise Failure('busy', 503) from None
            task.retries -= 1
        except OSError as exc:
            logging.exception('Media process or resource group unavailable')
            raise Failure('busy', 503) from exc

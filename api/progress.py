"""Small, public, best-effort measurements scoped to the current worker task."""
import contextlib
import contextvars
import logging
import time

_current = contextvars.ContextVar('transfer', default=None)


def public(value):
    if not isinstance(value, dict) or value.get('stage') not in ('previews', 'transfer', 'convert'):
        return {}
    total, done = value.get('total'), value.get('done')
    if type(total) != int or type(done) != int or not (0 <= done <= total and 1 <= total <= 48):
        return {}
    if value['stage'] != 'previews' and done == total:
        return {}
    result = dict(stage=value['stage'], done=done, total=total)
    size = value.get('size')
    count = value.get('bytes')
    if value['stage'] == 'transfer' and type(count) == int and 0 < count <= 3 * 190 * 1024**2:
        result['bytes'] = count
        if type(size) == int and count <= size <= 190 * 1024**2:
            result['size'] = size
    return result


@contextlib.contextmanager
def track(store, job_id, total, index=0):
    last = None
    next_at = 0

    def send(stage, done=index, **fields):
        nonlocal last, next_at
        now = time.monotonic()
        key = (stage, done, bool(fields))
        if key == last and now < next_at:
            return
        next_at, last = now + 0.5, key
        try:
            store.report(job_id, public(dict(stage=stage, done=done, total=total, **fields)))
        except Exception:
            # Progress reporting must never abort a download or trigger a second charge.
            logging.exception('Progress update failed for %s', job_id)

    token = _current.set(send)
    try:
        yield
    finally:
        _current.reset(token)


def report(stage, **fields):
    send = _current.get()
    if send:
        send(stage, **fields)

"""One recovery/cleanup owner per backend, separate bounded FIFO consumers."""
import os
import threading
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED


def slots(name):
    count = int(os.environ.get('CAPTAE_' + name + '_SLOTS', '1'))
    if not 1 <= count <= 4:
        raise ValueError(name + ' slots must be between 1 and 4')
    return count


def run_pool(factory, store, stop, probes, downloads):
    def consume(lane):
        worker = factory()
        while not stop.is_set():
            if not worker.step(lane):
                stop.wait(0.4)

    lanes = ['probe'] * probes + ['download'] * downloads
    store.cleanup()
    with ThreadPoolExecutor(max_workers=len(lanes), thread_name_prefix='captae') as pool:
        futures = [pool.submit(consume, lane) for lane in lanes]
        try:
            while not stop.is_set():
                finished, _ = wait(futures, timeout=15, return_when=FIRST_COMPLETED)
                if finished:
                    # Exit and let the service manager recover if a consumer crashed.
                    for f in finished:
                        f.result()
                    break
                store.cleanup()
        finally:
            stop.set()


def schedule(factory, store):
    run_pool(factory, store, threading.Event(), slots('PROBE'), slots('DOWNLOAD'))

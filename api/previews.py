"""Bounded server-side previews. Source URLs never leave the download worker."""
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
import progress
import media_guard
from pathlib import Path

from media import CDNS, Failure, response, safe_remote, site

MAX_PREVIEW_SOURCE = 8 * 1024 * 1024


def make_previews(info, entries, url, directory, run):
    deadline = time.monotonic() + 90
    media = info.get('media', [])
    supplied = info.get('_previews', {})
    domains = CDNS[site(url)]

    def render(entry):
        n = entry['n']
        if type(n) is not int or not 0 <= n <= 999 or time.monotonic() >= deadline:
            return None
        source = media[n - 1] if media and 0 < n <= len(media) else supplied.get(n, {})
        cover = source.get('thumbnail') or entry.get('thumbnail') or entry.get('thumb') or info.get('thumbnail')
        candidates = []
        if n == 0 and info.get('_preview_file'):
            candidates.append((Path(info['_preview_file']), 'frame'))
        sample = info.get('_preview_samples', {}).get(n)
        if source.get('kind') == 'video' and isinstance(sample, bytes) and 0 < len(sample) <= MAX_PREVIEW_SOURCE:
            candidates.append((sample, 'frame'))
        if isinstance(source.get('url'), str) and source['url']:
            candidates.append((source['url'], 'frame' if source.get('kind') == 'video' else 'image'))
        if isinstance(cover, str) and cover:
            if (site(url) == 'weibo.com' or (media_guard.enabled() and source.get('kind') == 'image')
                    or media_guard.prefer_lightweight(80)):
                # Prefer the platform's small preview. Keep the original for downloads.
                candidates.insert(0, (cover, 'image'))
            else:
                candidates.append((cover, 'cover'))
        original = directory / f'preview-source-{n}'
        target = directory / f'preview-{n}.jpg'
        for remote, kind in candidates:
            try:
                thumbnail = source.get('kind') == 'image' and remote == cover and cover != source.get('url')
                if time.monotonic() >= deadline or media_guard.preview_expired():
                    break
                if isinstance(remote, bytes):
                    original.write_bytes(remote)
                elif isinstance(remote, Path):
                    if not remote.resolve().is_relative_to((directory / 'preview-sample').resolve()) or remote.stat().st_size > MAX_PREVIEW_SOURCE:
                        raise Failure('unsupported_media')
                    shutil.copyfile(remote, original)
                else:
                    remote = safe_remote(remote, domains)
                    with response(remote, domains, url) as stream, original.open('wb') as output:
                        remaining = MAX_PREVIEW_SOURCE
                        while remaining:
                            if time.monotonic() >= deadline:
                                raise Failure('timeout')
                            chunk = stream.read(min(65536, remaining))
                            if not chunk:
                                break
                            output.write(chunk)
                            remaining -= len(chunk)
                    if not remaining and kind != 'frame':
                        raise Failure('too_large')
                small = thumbnail and original.stat().st_size <= 512 * 1024
                # Only local, bounded input is passed to FFmpeg, never a remote URL.
                run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-threads', '1', '-filter_threads', '1', '-max_alloc', '67108864',
                     '-protocol_whitelist', 'file,pipe', '-format_whitelist',
                     'mov,matroska,webm,mpegts,image2,jpeg_pipe,png_pipe,apng,webp_pipe,gif,heif,avif',
                     '-i', str(original), '-frames:v', '1', '-vf',
                     'scale=640:640:force_original_aspect_ratio=decrease', '-threads', '1',
                     '-q:v', '5', str(target)], directory, {'PATH': os.environ['PATH'], 'HOME': str(directory)},
                    12, 'no_media', 48 if small else 80)
                if not 0 < target.stat().st_size <= 512 * 1024:
                    raise Failure('too_large')
                return kind
            except (Failure, OSError, ValueError):
                target.unlink(missing_ok=True)
            finally:
                original.unlink(missing_ok=True)
        return None

    kinds = [None] * len(entries)
    progress.report('previews')
    if media_guard.enabled():
        # Keep the owning job's context (including its bounded wait) on this thread.
        for n, entry in enumerate(entries, start=1):
            kinds[n - 1] = render(entry)
            progress.report('previews', done=n)
    else:
        with ThreadPoolExecutor(max_workers=3) as pool:
            pending = {pool.submit(render, entry): i for i, entry in enumerate(entries)}
            for n, future in enumerate(as_completed(pending), start=1):
                kinds[pending[future]] = future.result()
                progress.report('previews', done=n)
    for entry, kind in zip(entries, kinds):
        # Private extractor metadata must not be exposed in task responses.
        entry.pop('thumbnail', None)
        entry.pop('thumb', None)
        if kind:
            entry['preview'] = kind

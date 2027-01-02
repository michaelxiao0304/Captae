"""Single byte ranges for native mobile video playback and resumable downloads."""
import os
import re


class FileSlice:
    def __init__(self, stream, length):
        self.stream, self.remaining = stream, length

    def __iter__(self):
        return self

    def __next__(self):
        try:
            data = self.stream.read(min(65536, self.remaining)) if self.remaining else b''
        except Exception:
            self.close()
            raise
        if not data:
            self.close()
            raise StopIteration
        self.remaining -= len(data)
        return data

    def close(self):
        self.stream.close()


def local_file(path, mime, env, start):
    stream = path.open('rb')
    size = os.fstat(stream.fileno()).st_size
    first, last, status = 0, size - 1, '200 OK'
    headers = [('Content-Type', mime), ('Cache-Control', 'private, no-store'), ('Accept-Ranges', 'bytes')]
    value = env.get('HTTP_RANGE')
    if value:
        match = re.fullmatch(r'bytes=([0-9]{0,20})-([0-9]{0,20})', value)
        if match and any(match.groups()):
            a, b = match.groups()
            first = int(a) if a else max(0, size - int(b))
            last = min(int(b), size - 1) if a and b else size - 1
        else:
            first, last = size, -1
        if first > last or first >= size:
            stream.close()
            start('416 Range Not Satisfiable', [*headers, ('Content-Range', f'bytes */{size}'), ('Content-Length', '0')])
            return []
        status = '206 Partial Content'
        headers.append(('Content-Range', f'bytes {first}-{last}/{size}'))
    length = last - first + 1
    try:
        stream.seek(first)
        start(status, [*headers, ('Content-Length', str(length))])
    except Exception:
        stream.close()
        raise

    return FileSlice(stream, length)

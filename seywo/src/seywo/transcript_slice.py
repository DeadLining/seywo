"""Read a fixed range of native JSONL while the host may append to it."""
import hashlib
import os


class TranscriptSlice:
    def __init__(self, stream, stop):
        self.stream = stream
        self.start = self.position = stream.tell()
        self.stop = stop
        self.digest = hashlib.sha256()

    def readline(self, size):
        data = self.stream.readline(min(size, max(0, self.stop - self.position)))
        self.position += len(data)
        self.digest.update(data)
        return data

    def tell(self):
        return self.position

    def verify(self, path, before):
        with path.open('rb') as current:
            after = os.fstat(current.fileno())
            if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
                raise ValueError('compact_transcript_changed')
            if (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns):
                return
            if after.st_size <= before.st_size:
                raise ValueError('compact_transcript_changed')
            current.seek(self.start)
            remaining = self.position - self.start
            digest = hashlib.sha256()
            while remaining:
                chunk = current.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError('compact_transcript_changed')
                digest.update(chunk)
                remaining -= len(chunk)
            if digest.digest() != self.digest.digest():
                raise ValueError('compact_transcript_changed')

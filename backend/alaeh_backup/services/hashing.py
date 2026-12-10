"""Hashing services."""
import gzip
import hashlib
from . import jobs

def hash_stream(fh, cancellable=False):
    h = hashlib.sha256()
    for chunk in iter(lambda: fh.read(1 << 20), b""):
        if cancellable:
            jobs.cancel_point()                  # Cancel must not wait for one huge file to finish
            jobs._feed(len(chunk))
        h.update(chunk)
    return h.hexdigest()

def hash_file(path, gz=False, cancellable=False):
    with (gzip.open(path, "rb") if gz else open(path, "rb")) as fh:
        return hash_stream(fh, cancellable)

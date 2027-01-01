"""Resume a private export onto a filesystem with high request latency."""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from export import STAGE, digest


def transfer(dest, root):
    os.umask(0o077)
    manifest = STAGE / "SHA256SUMS"
    if digest(manifest) != root:
        raise ValueError("wrong manifest root")
    if dest.is_symlink() or dest.stat().st_mode & 0o077 or dest.stat().st_uid != os.getuid():
        raise ValueError("insecure target")
    pairs = [row.split("  ", 1) for row in manifest.read_text().splitlines()] + [(root, "SHA256SUMS")]

    def copy(pair):
        expected, k = pair
        p = dest / k
        if p.is_symlink() or not p.resolve().is_relative_to(dest.resolve()):
            raise ValueError(k)
        if p.is_file():
            if digest(p) != expected:
                raise ValueError("conflicting file " + k)
        else:
            p.parent.mkdir(exist_ok=True, parents=True)
            temp = p.with_suffix(p.suffix + ".tmp")
            if temp.is_symlink():
                raise ValueError(k)
            body = (STAGE / k).read_bytes()
            with temp.open("wb") as f:
                f.write(body)
            temp.chmod(0o400)
            temp.replace(p)
        return p.stat().st_size

    total = 0
    t = time.monotonic()
    with ThreadPoolExecutor(12) as pool:
        for i, f in enumerate(as_completed([pool.submit(copy, p) for p in pairs]), 1):
            total += f.result()
            if i % 500 == 0 or i == len(pairs) or i in (100, 200):
                print("staged", i, total, round(time.monotonic() - t, 1), "s", flush=True)


if __name__ == "__main__":
    transfer(Path(sys.argv[1]), sys.argv[2])

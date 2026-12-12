"""Inspect the actual release archives offline without extracting their contents."""
from pathlib import Path, PurePosixPath
import re
import sys
import tarfile
import zipfile

DATA = {
    "paper_trackr/templates/newsletter_template.html",
    "paper_trackr/summarizers/scitldr/conda-linux-64.lock",
    "paper_trackr/summarizers/scitldr/pip-linux-64.lock",
}
BLOCKED = re.compile(
    rb"(?im)^Author-email:|@gmail[.]com|-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"
    rb"|\bhf_[a-zA-Z0-9]{30,}|\bya29[.][\w-]{20,}|private-fixture-canary"
)


def check(entries):
    seen = set()
    for name, content in entries:
        path = PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or name in seen:
            raise ValueError("Unsafe archive path")
        seen.add(name)
        if name.startswith("paper_trackr/"):
            if path.suffix != ".py" and name not in DATA:
                raise ValueError("Unexpected application data in package")
        elif not (name in {"README.md", "LICENSE", "PKG-INFO", "pyproject.toml", "setup.cfg",
                           "MANIFEST.in"} or
                  re.fullmatch(r"tests/test_[\w]+\.py|paper_trackr\.egg-info/[\w.-]+", name) or
                  re.fullmatch(r"paper_trackr-[\w.+-]+\.dist-info/(?:licenses/LICENSE|[\w.]+)", name)):
            raise ValueError("Unexpected distribution file")
        if BLOCKED.search(content):
            raise ValueError("Private data pattern in distribution")
    if not DATA.issubset(seen):
        raise ValueError("Missing template or model lock")


def inspect(directory):
    wheel, = directory.glob("*.whl")
    source, = directory.glob("*.tar.gz")
    with zipfile.ZipFile(wheel) as archive:
        check((info.filename, archive.read(info)) for info in archive.infolist() if not info.is_dir())
    with tarfile.open(source) as archive:
        if any(not (entry.isdir() or entry.isfile()) for entry in archive):
            raise ValueError("Unexpected link or special file")
        check((entry.name.partition("/")[2], archive.extractfile(entry).read())
              for entry in archive if entry.isfile())


if __name__ == "__main__":
    inspect(Path(sys.argv[1]))

"""A release's files: read from where it is published, checked against what it publishes, unpacked whole.

A release publishes its files beside a ``SHA256SUMS`` that lists each one's hash, and a signature over that
list. Trusting a file from it is four separate questions, each its own part here, handed what it touches
and nothing more:

* :class:`Source` — where the files are, and whether they can be reached;
* :class:`Checksums` — what the release says each file is;
* :class:`Gpg` — whether those checksums were signed by the release key;
* :func:`unpack` — writing a file's members whole, or none of them under the name anything reads.

A :class:`Release` is the first three in the one order that is safe: the checksums, their signature, and only
then the file. Everything it refuses is a :class:`Refused`, so a caller that has its own sentence for an
unreachable site or a platform not yet built catches those and passes the rest on as they are.

A release that is both verified and unsigned at once is a contradiction and is refused (`dev00-1-1-ur04`); the
checksum always runs and the signature where it can (`dev00-1-1-nfr1`).

This module knows no language and no launcher, and imports nothing from the package.
"""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, NamedTuple


class Refused(Exception):
    """A release that was not trusted, or could not be reached. Never an answer about the project's tests."""


class Unreachable(Refused):
    """A file of the release could not be fetched."""

    def __init__(self, url: str, reason: str):
        super().__init__(f"{url} could not be fetched ({reason})")
        self.url, self.reason = url, reason


class NotPublished(Refused):
    """The release lists no file of that name; ``published`` is what it does list."""

    def __init__(self, name: str, published: list[str]):
        super().__init__(f"{name} is not published; the release has {', '.join(published) or 'nothing'}")
        self.name, self.published = name, published


class SignatureRefused(Refused):
    """The release is signed and the signature was not the release key's, or the key is not here to check."""


class Mismatch(Refused):
    """A file whose hash is not the one the release published for it."""


class Lacking(Refused):
    """A zip that does not carry every member it was to be read for."""

    def __init__(self, members: list[str]):
        super().__init__(f"lacks {', '.join(members)} — refused, nothing unpacked")
        self.members = members


class Source:
    """The place a release's files are, read with an opener that is handed in."""

    def __init__(self, base: str, opener: Callable = urllib.request.urlopen, timeout: float = 60):
        self._base, self._opener, self._timeout = base.rstrip("/"), opener, timeout

    def url(self, path: str) -> str:
        return f"{self._base}/{path}"

    def get(self, path: str) -> bytes:
        url = self.url(path)
        try:
            with self._opener(url, timeout=self._timeout) as answer:
                return answer.read()
        except (urllib.error.URLError, OSError, TimeoutError) as unreachable:
            raise Unreachable(url, str(unreachable)) from None


class Checksums:
    """``SHA256SUMS``: a hash and a name to a line, the name optionally marked as binary with a ``*``."""

    def __init__(self, published: dict[str, str]):
        self._published = published

    @classmethod
    def read(cls, text: bytes) -> "Checksums":
        published = {}
        for line in text.decode("utf-8", "replace").splitlines():
            fields = line.split()
            if len(fields) == 2:
                published[fields[1].lstrip("*")] = fields[0].lower()
        return cls(published)

    def of(self, name: str) -> str | None:
        return self._published.get(name)

    def names(self) -> list[str]:
        return list(self._published)


class Gpg:
    """Whether the checksums were signed by one key, asked of `gpg` when this machine has it.

    The signature is checked when it can be and said either way. One that fails is refused; a machine that
    cannot check one is told why, which is a different thing.
    """

    def __init__(self, key: str, which: Callable = shutil.which, run: Callable = subprocess.run):
        self._key, self._which, self._run = key, which, run

    def check(self, sums: bytes, signed: bytes) -> str:
        gpg = self._which("gpg")
        if gpg is None:
            return "gpg is not installed, so the signature was not checked"
        if not signed:
            return "no signature published beside this release"
        if self._run([gpg, "--batch", "--list-keys", self._key], capture_output=True).returncode != 0:
            raise SignatureRefused(
                f"the release IS signed and this machine has no copy of {self._key} to check it "
                f"against. That is a keyring problem here, not a problem with the release.\n"
                f"  gpg --recv-keys {self._key}")
        with tempfile.TemporaryDirectory() as scratch:
            (Path(scratch) / "SHA256SUMS").write_bytes(sums)
            (Path(scratch) / "SHA256SUMS.asc").write_bytes(signed)
            checked = self._run(
                [gpg, "--batch", "--status-fd", "1", "--verify",
                 str(Path(scratch) / "SHA256SUMS.asc"), str(Path(scratch) / "SHA256SUMS")],
                capture_output=True, encoding="utf-8", errors="replace")
        # The primary key is the last field of VALIDSIG; the first is the signing subkey.
        if any(line.startswith("[GNUPG:] VALIDSIG ") and line.split()[-1] == self._key
               for line in checked.stdout.splitlines()):
            return f"signature ok ({self._key})"
        raise SignatureRefused(f"the signature did NOT verify against {self._key} — refused, nothing unpacked")


class Fetched(NamedTuple):
    """A file of a release, and what was said of the release's signature on the way to it."""

    data: bytes
    signature: str


class Release:
    """A source and a verifier, in the one order that is safe: the checksums, their signature, then the file."""

    def __init__(self, source: Source, gpg: Gpg):
        self._source, self._gpg = source, gpg

    def fetch(self, name: str) -> Fetched:
        sums = self._source.get("SHA256SUMS")
        checksums = Checksums.read(sums)
        expected = checksums.of(name)
        if expected is None:
            raise NotPublished(name, checksums.names())
        try:
            signed = self._source.get("SHA256SUMS.asc")
        except Unreachable:
            signed = b""
        signature = self._gpg.check(sums, signed)
        data = self._source.get(name)
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise Mismatch(
                f"{name} does not match its checksum in {self._source.url('SHA256SUMS')} — refused, nothing "
                f"unpacked\n  expected {expected}\n  got      {actual}")
        return Fetched(data, signature)


def unpack(data: bytes, members: tuple[str, ...] | list[str], into: Path) -> None:
    """Every member of a zip written under ``into`` whole, or a refusal before any is.

    Each is written under a name nothing looks for and then moved into place, so an interrupted unpack
    leaves partial files the next run ignores, never a partial file under the trusted name.
    """
    with zipfile.ZipFile(io.BytesIO(data)) as bundle:
        carried = set(bundle.namelist())
        lacking = [member for member in members if member not in carried]
        if lacking:
            raise Lacking(lacking)
        for member in members:
            target = into / member
            target.parent.mkdir(parents=True, exist_ok=True)
            partial = target.with_name(f"{target.name}.{os.getpid()}.part")
            partial.write_bytes(bundle.read(member))
            partial.replace(target)

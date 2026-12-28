"""A release's files: read from where it is published, checked against what it publishes, unpacked whole.

The .NET launcher fetched its adapter in one 78-line function that read a URL, parsed a checksum list, asked
`gpg`, hashed, and unpacked atomically, and its tests could only drive all five at once, with a site on disk
and a fake `gpg` script on `PATH`. Each is now a part that is handed what it touches: a `Source` its opener,
`Gpg` its lookup and its runner. A `Release` is those parts in one order. The end-to-end tests in
`test_artifact.py` still drive the whole of it through a real `file://` site, unchanged.

**Technical, so in tests and not in the spec:** an author is told a release's adapter is checked against its
checksum and signature before it is trusted (`dev00-1-1-nfr1`, `dev00-1-1-sr5`). How the checking is divided
is not something they are told.
"""

import ast
import hashlib
import io
import subprocess
import urllib.error
import zipfile
from pathlib import Path

import pytest

from plumb import release

KEY = "ABCD" * 10
SRC = Path(release.__file__).parent


# ---- Source: where a release's files are -------------------------------------------------------


class Answer:
    def __init__(self, data): self.data = data
    def read(self): return self.data
    def __enter__(self): return self
    def __exit__(self, *exc): return False


def test_a_source_reads_a_file_beside_the_release_whatever_the_base_ends_with():
    asked = []
    source = release.Source("https://site/1.2.3/", opener=lambda url, timeout: asked.append((url, timeout)) or Answer(b"x"))
    assert source.get("SHA256SUMS") == b"x"
    assert source.url("a.zip") == "https://site/1.2.3/a.zip"
    assert asked == [("https://site/1.2.3/SHA256SUMS", 60)]


@pytest.mark.parametrize("failure", [urllib.error.URLError("down"), OSError("no route"), TimeoutError("slow")])
def test_a_file_that_cannot_be_reached_is_unreachable_and_says_where_and_why(failure):
    def refuse(url, timeout):
        raise failure
    with pytest.raises(release.Unreachable) as caught:
        release.Source("https://site/1", opener=refuse).get("a.zip")
    assert caught.value.url == "https://site/1/a.zip" and str(failure.reason if hasattr(failure, "reason") else failure) in caught.value.reason


def test_a_failure_that_is_not_about_reaching_the_site_is_not_hidden_as_unreachable():
    def broken(url, timeout):
        raise ValueError("a bug")
    with pytest.raises(ValueError):
        release.Source("https://site/1", opener=broken).get("a")


# ---- Checksums: what the release says its files are --------------------------------------------


SUMS = (b"AAAA1111  plumb-dotnet-linux-x64.zip\n"
        b"bbbb2222 *plumb-dotnet-win-x64.zip\n"
        b"junk\n"
        b"one two three\n"
        b"\n")


def test_checksums_read_a_name_and_its_hash_whichever_way_it_was_written():
    sums = release.Checksums.read(SUMS)
    assert sums.of("plumb-dotnet-linux-x64.zip") == "aaaa1111", "a hash is compared in lower case"
    assert sums.of("plumb-dotnet-win-x64.zip") == "bbbb2222", "a binary-mode marker is not part of the name"


def test_a_line_that_is_not_a_hash_and_a_name_is_ignored():
    assert release.Checksums.read(SUMS).names() == ["plumb-dotnet-linux-x64.zip", "plumb-dotnet-win-x64.zip"]


def test_a_name_the_release_does_not_publish_has_no_checksum():
    assert release.Checksums.read(SUMS).of("plumb-dotnet-osx-arm64.zip") is None
    assert release.Checksums.read(b"").names() == []


# ---- Gpg: whether the checksums were signed by the release key ---------------------------------


class Run:
    """A stand-in for `subprocess.run` that records what it was asked and what the files held when it was."""

    def __init__(self, listed=0, status=""):
        self.calls, self.listed, self.status, self.files = [], listed, status, {}

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        if "--list-keys" in command:
            return subprocess.CompletedProcess(command, self.listed, stdout="", stderr="")
        for argument in command[-2:]:
            self.files[Path(argument).name] = Path(argument).read_bytes()
        return subprocess.CompletedProcess(command, 0, stdout=self.status, stderr="")


def _gpg(run=None, installed=True):
    run = run or Run()
    return release.Gpg(KEY, which=lambda name: "/usr/bin/gpg" if installed else None, run=run), run


def test_a_machine_without_gpg_is_told_the_signature_was_not_checked_and_the_release_is_not_refused():
    gpg, run = _gpg(installed=False)
    assert gpg.check(b"s", b"sig") == "gpg is not installed, so the signature was not checked"
    assert run.calls == []


def test_a_release_with_no_signature_is_told_so_and_is_not_refused():
    gpg, run = _gpg()
    assert gpg.check(b"s", b"") == "no signature published beside this release"
    assert run.calls == []


def test_a_signed_release_and_no_copy_of_its_key_is_a_keyring_problem_said_as_that():
    gpg, _ = _gpg(Run(listed=2))
    with pytest.raises(release.SignatureRefused, match=f"IS signed and this machine has no copy of {KEY}") as caught:
        gpg.check(b"s", b"sig")
    assert f"gpg --recv-keys {KEY}" in str(caught.value) and "keyring problem here" in str(caught.value)


def test_a_signature_made_by_the_release_key_is_ok_whichever_subkey_signed():
    """The primary key is the last field of VALIDSIG; the first is the signing subkey, which rotates."""
    gpg, run = _gpg(Run(status=f"[GNUPG:] GOODSIG x\n[GNUPG:] VALIDSIG {'F' * 40} 2026-01-01 1 0 4 0 1 10 00 {KEY}\n"))
    assert gpg.check(b"the sums", b"the sig") == f"signature ok ({KEY})"
    assert run.files == {"SHA256SUMS.asc": b"the sig", "SHA256SUMS": b"the sums"}, "gpg is shown both, as files"
    assert run.calls[-1][:5] == ["/usr/bin/gpg", "--batch", "--status-fd", "1", "--verify"]


def test_a_valid_signature_by_some_other_key_is_refused():
    gpg, _ = _gpg(Run(status=f"[GNUPG:] VALIDSIG {KEY} 2026-01-01 1 0 4 0 1 10 00 {'E' * 40}\n"))
    with pytest.raises(release.SignatureRefused, match=f"did NOT verify against {KEY} — refused, nothing unpacked"):
        gpg.check(b"s", b"sig")


def test_a_signature_gpg_could_not_verify_is_refused():
    gpg, _ = _gpg(Run(status="[GNUPG:] BADSIG x\n"))
    with pytest.raises(release.SignatureRefused, match="did NOT verify"):
        gpg.check(b"s", b"sig")


def test_a_refusal_is_not_a_failure_to_reach_anything():
    assert not issubclass(release.SignatureRefused, release.Unreachable)
    assert issubclass(release.SignatureRefused, release.Refused)


# ---- unpack: whole files, or none under the trusted name ---------------------------------------


def _zip(**members) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as bundle:
        for name, data in members.items():
            bundle.writestr(name.replace("__", "/"), data)
    return out.getvalue()


def test_every_member_is_written_under_its_own_name_with_its_folders(tmp_path):
    data = _zip(a="1", instrumenter__linux__lib__x="2")
    release.unpack(data, ("a", "instrumenter/linux/lib/x"), tmp_path)
    assert (tmp_path / "a").read_text() == "1" and (tmp_path / "instrumenter/linux/lib/x").read_text() == "2"


def test_nothing_partial_is_left_beside_what_was_written(tmp_path):
    release.unpack(_zip(a="1", b="2"), ("a", "b"), tmp_path)
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["a", "b"]


def test_a_member_the_zip_lacks_refuses_all_of_it_before_anything_is_written(tmp_path):
    with pytest.raises(release.Lacking, match="lacks b, c") as caught:
        release.unpack(_zip(a="1"), ("a", "b", "c"), tmp_path)
    assert caught.value.members == ["b", "c"] and not any(tmp_path.iterdir())


def test_a_write_that_dies_midway_leaves_no_file_under_the_trusted_name(tmp_path, monkeypatch):
    real = Path.write_bytes
    def dying(self, data):
        if self.name.startswith("b."):
            raise OSError("disk full")
        return real(self, data)
    monkeypatch.setattr(Path, "write_bytes", dying)
    with pytest.raises(OSError):
        release.unpack(_zip(a="1", b="2"), ("a", "b"), tmp_path)
    assert (tmp_path / "a").read_text() == "1" and not (tmp_path / "b").exists()


# ---- Release: those parts in one order ---------------------------------------------------------


NAME = "plumb-dotnet-linux-x64.zip"


class Site:
    """A release served from a dict, remembering the order its files were asked for in."""

    def __init__(self, files):
        self.files, self.asked = files, []

    def get(self, path):
        self.asked.append(path)
        if path not in self.files:
            raise release.Unreachable(f"https://site/1/{path}", "404")
        return self.files[path]

    def url(self, path):
        return f"https://site/1/{path}"


class Verdict:
    def __init__(self, says="signature ok", refuses=False):
        self.says, self.refuses, self.seen = says, refuses, None

    def check(self, sums, signed):
        self.seen = (sums, signed)
        if self.refuses:
            raise release.SignatureRefused("the signature did NOT verify")
        return self.says


def _release(data=b"zip bytes", published=None, extra=None, verdict=None):
    digest = published if published is not None else hashlib.sha256(data).hexdigest()
    files = {"SHA256SUMS": f"{digest}  {NAME}\n".encode(), NAME: data, **(extra or {})}
    site = Site(files)
    return release.Release(site, verdict or Verdict()), site


def test_a_release_is_read_checked_and_handed_back_with_what_was_said_of_its_signature():
    one, site = _release(extra={"SHA256SUMS.asc": b"sig"})
    got = one.fetch(NAME)
    assert got.data == b"zip bytes" and got.signature == "signature ok"
    assert site.asked == ["SHA256SUMS", "SHA256SUMS.asc", NAME], "the checksums, their signature, and only then the file"


def test_a_signature_the_site_does_not_serve_is_read_as_none_published():
    verdict = Verdict("no signature published beside this release")
    one, site = _release(verdict=verdict)
    assert one.fetch(NAME).signature.startswith("no signature")
    assert verdict.seen[1] == b""


def test_a_file_the_release_does_not_publish_is_said_with_what_it_does_and_nothing_else_is_fetched():
    one, site = _release()
    with pytest.raises(release.NotPublished) as caught:
        one.fetch("plumb-dotnet-osx-arm64.zip")
    assert caught.value.name == "plumb-dotnet-osx-arm64.zip" and caught.value.published == [NAME]
    assert site.asked == ["SHA256SUMS"]


def test_a_signature_that_is_refused_stops_before_the_file_is_fetched():
    one, site = _release(extra={"SHA256SUMS.asc": b"sig"}, verdict=Verdict(refuses=True))
    with pytest.raises(release.SignatureRefused):
        one.fetch(NAME)
    assert NAME not in site.asked


def test_a_file_that_does_not_match_its_checksum_is_refused_with_both_hashes():
    one, _ = _release(published="0" * 64)
    with pytest.raises(release.Mismatch) as caught:
        one.fetch(NAME)
    text = str(caught.value)
    assert f"{NAME} does not match its checksum in https://site/1/SHA256SUMS — refused, nothing unpacked" in text
    assert f"expected {'0' * 64}" in text and f"got      {hashlib.sha256(b'zip bytes').hexdigest()}" in text


def test_a_release_that_cannot_be_reached_is_unreachable_whichever_file_it_was():
    one = release.Release(Site({}), Verdict())
    with pytest.raises(release.Unreachable) as caught:
        one.fetch(NAME)
    assert caught.value.url.endswith("/SHA256SUMS")


def test_every_refusal_is_one_kind_so_a_caller_can_catch_the_family():
    for kind in (release.Mismatch, release.SignatureRefused, release.Lacking, release.NotPublished, release.Unreachable):
        assert issubclass(kind, release.Refused)


# ---- where the parts are and are not -----------------------------------------------------------


def test_the_release_module_knows_no_launcher_and_no_language():
    tree = ast.parse((SRC / "release.py").read_text(encoding="utf-8"))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | \
               {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m.startswith("plumb") for m in imported), sorted(imported)


def test_the_dotnet_launcher_composes_a_release_and_does_none_of_the_fetching_itself():
    source = (SRC / "launchers" / "dotnet.py").read_text(encoding="utf-8")
    for fragment in ("urllib", "hashlib", "zipfile", "VALIDSIG", "--list-keys", ".part"):
        assert fragment not in source, f"{fragment!r} is the release module's work"

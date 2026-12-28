"""The shippable artifact, and running an adapter somewhere other than here (chapter 9).

`dev00-1-1` — obtainable without this repository — is deliberately **not** cited from here. Nothing in
this file downloads an artifact into an environment it did not build, which is the whole of what
that story claims; asserting the pieces and citing the whole is how a story comes to read PROVEN
on the strength of tests that never asked it.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from plumb import runfile
from plumb.config import Config
from plumb.launchers import dotnet as dotnet_launcher
from plumb.launchers.java import _bundled_jar
from plumb.launchers.python import (_absolute, _interpreter, _own_path, _shadowing_root,
                                    _subprocess_path)


@pytest.mark.proves("dev07-3-3", depth="component")
@pytest.mark.proves("dev00-1-2", depth="component")
def test_both_adapters_are_handed_the_same_resolved_facts(tmp_path):
    """The launcher's job is identical in both directions, which is what makes a third language a
    third reader of one file rather than a third shape of orchestration."""
    config = Config.parse(
        'entry_points = ["app.cli:main"]\nproduction = ["src/app"]\n'
        '[archetypes]\n"S-2" = "structural"\n', root=tmp_path)
    written = runfile.write(config, tmp_path / "run.tsv",
                            pytest_args=("tests/",), mutation=True)
    facts = runfile.read(written)

    assert runfile.values(facts, runfile.ENTRY_POINT) == ("app.cli:main",)
    assert runfile.values(facts, runfile.PRODUCTION) == ("src/app",)
    # Membership, not equality: the archetype registry is process-global by design, so a run
    # that executed a spec has more in it than this config named. The merge is the behaviour —
    # config supplies what an unexecuted spec cannot, and the spec declares over the top.
    assert ["S-2", "structural"] in facts[runfile.ARCHETYPE]
    assert runfile.values(facts, runfile.PYTEST_ARG) == ("tests/",)
    assert runfile.values(facts, runfile.MUTATION) == ("true",)


@pytest.mark.proves("dev07-5-1", depth="unit")
def test_an_absent_run_file_reads_as_nothing_declared(tmp_path):
    assert runfile.read(tmp_path / "absent.tsv") == {}


def test_a_venv_interpreter_is_never_resolved_through_its_symlink(tmp_path):
    """A venv's `bin/python` is a symlink to the base interpreter, and Python derives `sys.prefix`
    from the path it was *invoked* by — so following the link runs the base interpreter without
    the project's own packages, its test framework included.

    This shipped once and passed its first check anyway, because the machine also had pytest
    installed globally: the venv was destroyed and the run succeeded on the wrong interpreter.
    """
    venv = tmp_path / ".venv" / "bin"
    venv.mkdir(parents=True)
    link = venv / "python"
    link.symlink_to(sys.executable)

    chosen = _interpreter(Config(root=tmp_path))

    assert chosen == link, "the venv's own path, not what it points at"
    assert chosen != Path(os.path.realpath(sys.executable)) or Path(sys.executable) == link
    assert _absolute(link) == link


def test_a_declared_interpreter_beats_a_discovered_one(tmp_path):
    (tmp_path / ".venv" / "bin").mkdir(parents=True)
    (tmp_path / ".venv" / "bin" / "python").symlink_to(sys.executable)
    config = Config.parse(f'[python]\ninterpreter = "{sys.executable}"\n', root=tmp_path)

    assert _interpreter(config) == Path(sys.executable)


def test_with_no_project_interpreter_the_adapter_stays_in_this_process(tmp_path):
    """The fast path is not only speed — the tracer sees frames in the process it is installed
    in, so a caller driving the library directly keeps working exactly as before."""
    assert _interpreter(Config(root=tmp_path)) == Path(sys.executable)


def test_the_java_adapter_is_found_without_being_configured():
    """It ships inside the artifact, so where it lives is Plumb's business rather than a setting
    an adopter has to keep correct. From a checkout that is the compiled jar, if one is built."""
    found = _bundled_jar()
    assert found == "" or found.endswith("plumb-java.jar")


def _project_named_like_the_tool(tmp_path):
    """A project whose production package has the same name as the tool's own — which is Plumb
    tracing itself, and the only shape where the artifact can shadow the code under test."""
    ours = (tmp_path / "src" / "plumb")
    ours.mkdir(parents=True)
    (ours / "__init__.py").write_text("")
    return Config.parse(f'production = ["{ours}"]\n', root=tmp_path)


@pytest.mark.proves("dev07-1-1", depth="unit")
def test_a_project_shadowing_the_tool_leaves_this_process(tmp_path):
    """The fast path is safe only while the project has no package by our name. In-process,
    ``sys.modules`` already holds the tool's copy and no path setting can dislodge an import that
    has happened — so the suite exercises the *shipped* copy instead of the tree. Run from the
    artifact this reported 1 proven of 84 where source read 41, silently and in the flattering
    direction: a passing suite over the wrong code."""
    plain = Config.parse('production = ["src"]\n', root=tmp_path)
    (tmp_path / "src").mkdir()

    assert _shadowing_root(plain) is None
    assert _shadowing_root(_project_named_like_the_tool(tmp_path)) == str(tmp_path / "src")


@pytest.mark.proves("dev07-1-1", depth="unit")
def test_the_project_is_imported_before_the_artifact(tmp_path):
    """The artifact puts itself on the child's path so a foreign interpreter can import the
    adapter. Ahead of the project it shadowed the project's own package, so the suite exercised
    the shipped copy instead of the tree: every behavioural story read `inert`, and self-tracing
    reported 1 proven where the same commit run from source read 41."""
    config = _project_named_like_the_tool(tmp_path)

    parts = _subprocess_path(config, lambda line: None).split(os.pathsep)

    assert parts.index(str(tmp_path / "src")) < parts.index(_own_path())


@pytest.mark.proves("dev07-5-1", depth="unit")
def test_a_project_shadowing_the_tool_is_surfaced_not_silent(tmp_path):
    """Which copy of itself the tool just ran is the one thing a reader cannot recover from the
    board afterwards, so it is reported rather than inferred."""
    said = []

    _subprocess_path(_project_named_like_the_tool(tmp_path), said.append)

    assert any(str(tmp_path / "src") in line for line in said)


def test_an_inherited_pythonpath_survives(tmp_path, monkeypatch):
    """A project entitled to set PYTHONPATH is entitled to have it reach the adapter; the old
    line replaced the variable outright."""
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "vendor"))
    config = Config.parse('production = ["src"]\n', root=tmp_path)

    parts = _subprocess_path(config, lambda line: None).split(os.pathsep)

    assert str(tmp_path / "vendor") in parts
    assert parts.index(str(tmp_path / "vendor")) < parts.index(_own_path())


def test_the_python_adapter_runs_from_a_run_file_and_writes_a_manifest(tmp_path):
    """The out-of-process contract, exercised the way the launcher exercises it. Without this,
    the only thing proving the subprocess path is an installed artifact nobody has run yet."""
    (tmp_path / "src" / "app").mkdir(parents=True)
    (tmp_path / "src" / "app" / "__init__.py").write_text("")
    (tmp_path / "src" / "app" / "core.py").write_text("def entry(n):\n    return n * 2\n")
    (tmp_path / "test_gen.py").write_text(
        "import sys, pytest\n"
        f"sys.path.insert(0, {str(tmp_path / 'src')!r})\n"
        '@pytest.mark.proves("APP-1", depth="wiring")\n'
        "def test_it():\n"
        "    from app.core import entry\n"
        "    assert entry(2) == 4\n"
    )
    config = Config.parse(
        f'production = ["{tmp_path / "src" / "app"}"]\nentry_points = ["app.core:entry"]\n',
        root=tmp_path)
    run_file = runfile.write(config, tmp_path / "run.tsv")
    manifest = tmp_path / "manifest.json"

    completed = subprocess.run(
        [sys.executable, "-m", "plumb.adapters.python", str(run_file), str(manifest)],
        cwd=tmp_path, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent / "src")})

    assert completed.returncode == 0, completed.stderr
    from plumb.core.manifest import Manifest

    read = Manifest.read(manifest)
    assert "APP-1" in read.stories, "a manifest produced by an adapter this process did not host"


@pytest.mark.proves("dev08", depth="component")
def test_a_project_declares_several_adapters_each_with_its_own_surface(tmp_path):
    """Production code and entry points are adapter-native (`dev07-1-3`) — a Java package and a
    Python module path are not the same kind of name — so they cannot be shared and each adapter
    gets its own block. One plumb.toml stays the single home; two files would be two sources of
    truth about one project."""
    config = Config.parse('''
specs = ["APP"]
[[adapters]]
adapter = "python"
production = ["src/app"]
entry_points = ["app.cli:main"]
[[adapters]]
adapter = "java"
production = ["com.example.app.*"]
sources = ["src/main/java"]
''', root=tmp_path)

    declared = config.adapters()

    assert [a.adapter for a in declared] == ["python", "java"]
    assert declared[0].entry_points == ("app.cli:main",)
    assert declared[1].production == ("com.example.app.*",)
    assert declared[1].sources == ("src/main/java",), "named apart where a language needs them apart"
    assert all(a.specs == ("APP",) for a in declared), "what the project declares about itself is shared"


@pytest.mark.proves("dev08", depth="unit")
def test_one_adapter_declared_the_ordinary_way_is_unchanged(tmp_path):
    """The single-language path must not pay for the multi-language one."""
    config = Config.parse('adapter = "python"\nproduction = ["src/app"]\n', root=tmp_path)

    assert config.adapters() == (config,)


@pytest.mark.proves("dev00-1-1", depth="component")
def test_the_bundled_vocabulary_is_the_one_published_to_maven_central():
    """Two jars carry the citation vocabulary — the one bundled in the artifact and the one on
    Maven Central — and nothing kept them equal.

    A build naming one source outright while the pom compiles the whole module ships two different
    vocabularies: an annotation exists for an adopter who took the coordinate and does not exist
    for one who took what we bundled. Same tool, same version, and the difference is invisible
    until a citation will not compile.

    Read from the sources the module owns rather than from a list here, because a list here is a
    third copy that goes stale the same way.
    """
    import zipfile

    module = Path(__file__).parent.parent / "adapters" / "java" / "annotations"
    bundled = Path(__file__).parent.parent / "adapters" / "java" / "build" / "plumb-annotations.jar"
    if not bundled.is_file():
        pytest.skip("no jar built in this checkout — "
                    "`mvn -f adapters/java/pom.xml package` makes one")

    declared = {source.stem for source in (module / "src/main/java/org/plumbspec").glob("*.java")}
    packaged = {name.split("/")[-1].removesuffix(".class").split("$")[0]
                for name in zipfile.ZipFile(bundled).namelist() if name.endswith(".class")}

    assert packaged == declared, (
        f"the bundled jar carries {sorted(packaged)} and the module declares {sorted(declared)} — "
        "an adopter taking the Maven coordinate would get a different vocabulary from one taking "
        "the artifact")
    # The adapter module compiles the vocabulary's whole source directory rather than a named
    # file, which is what keeps the two jars carrying the same set.
    adapter_pom = (module.parent / "adapter" / "pom.xml").read_text()
    assert "annotations/src/main/java" in adapter_pom, \
        "the adapter must add the vocabulary's source directory, not a named file, or these drift"


RELEASE_KEY = "208BC1279656FEEA7C2F9A1D830604D51CA7D4FB"

DOTNET_ZIP = {
    "PlumbSpec.Adapter.dll": b"MZ adapter",
    "PlumbSpec.Adapter.runtimeconfig.json": b'{"runtimeOptions": {}}',
    "instrumenter/linux-x64/PlumbInstrumenter.so": b"\x7fELF instrumenter",
    "instrumenter/linux-x64/PlumbInstrumenter.config": b"<config/>",
    "instrumenter/linux-x64/lib/libxml2.so.2": b"\x7fELF libxml2",
    "instrumenter/linux-x64/lib/libxml2.Copyright": b"MIT",
}


def _release(tmp_path, monkeypatch, members=DOTNET_ZIP, *, rid="linux-x64", sums=None, signed=False):
    """A stand-in release beside the installer, as plumb-ops publishes one: the zip for a platform
    and the SHA256SUMS that names it, served from a directory. Files, not a build — what is under
    test is how the tool fetches, checks and unpacks what the release publishes."""
    import hashlib
    import zipfile

    import plumb

    monkeypatch.setattr(plumb, "__version__", "9.9.9")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setenv("PLUMB_BASE_URL", (tmp_path / "site").as_uri())
    release = tmp_path / "site" / "9.9.9"
    release.mkdir(parents=True)
    name = f"plumb-dotnet-{rid}.zip"
    with zipfile.ZipFile(release / name, "w") as bundle:
        for member, data in members.items():
            bundle.writestr(member, data)
    digest = hashlib.sha256((release / name).read_bytes()).hexdigest()
    (release / "SHA256SUMS").write_text(
        sums if sums is not None else f"{'0' * 64}  plumb.pyz\n{digest}  {name}\n")
    if signed:
        (release / "SHA256SUMS.asc").write_text("-----BEGIN PGP SIGNATURE-----\n")
    return release


def _gpg(tmp_path, monkeypatch, *, has_key=True, valid=True):
    """A gpg on the path that answers as a real one does about the release key: the primary
    fingerprint last on VALIDSIG, the signing subkey first."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gpg = bin_dir / "gpg"
    # Built outside the f-string: a backslash inside an f-string expression is legal only from
    # Python 3.12, and this suite runs on the 3.9 floor and on CI's 3.11.
    status = (f'"[GNUPG:] VALIDSIG 1111111111111111111111111111111111111111 2026-10-01 0 4 0 22 8 00 '
              f'{RELEASE_KEY}"' if valid else '"[GNUPG:] BADSIG 830604D51CA7D4FB"')
    gpg.write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        f'  *--list-keys*) exit {0 if has_key else 2} ;;\n'
        f'  *--verify*) echo {status}; exit {0 if valid else 1} ;;\n'
        "esac\n")
    gpg.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir))


def _no_gpg(tmp_path, monkeypatch):
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))


def _cached(tmp_path):
    return tmp_path / "cache" / "plumb" / "9.9.9" / "dotnet"


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_the_dotnet_adapter_is_fetched_for_its_platform_checked_and_unpacked(tmp_path, monkeypatch):
    """`dev00-1-1-sr5`: the .NET adapter is published beside the artifact, one zip per platform, and
    the first run that declares it fetches the running platform's, checks it against the release's
    SHA256SUMS and unpacks it to a cache keyed by version — the collector beside its runtime config,
    the instrumenter beside the config the engine finds it by. Which verification ran is said
    (`dev00-1-1-ur03`)."""
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch)
    _no_gpg(tmp_path, monkeypatch)
    said = []
    folder = _fetched_dotnet("linux-x64", said.append)
    assert folder == _cached(tmp_path)
    assert (folder / "PlumbSpec.Adapter.dll").read_bytes() == b"MZ adapter"
    assert (folder / "PlumbSpec.Adapter.runtimeconfig.json").is_file()
    assert (folder / "instrumenter" / "linux-x64" / "PlumbInstrumenter.so").read_bytes() == b"\x7fELF instrumenter"
    assert (folder / "instrumenter" / "linux-x64" / "PlumbInstrumenter.config").read_bytes() == b"<config/>"
    # The library the engine may need and the machine may lack (`dev07-1-3-sr17`), with the notice
    # its licence asks to travel with it.
    assert (folder / "instrumenter" / "linux-x64" / "lib" / "libxml2.so.2").read_bytes() == b"\x7fELF libxml2"
    assert (folder / "instrumenter" / "linux-x64" / "lib" / "libxml2.Copyright").is_file()
    told = "\n".join(said)
    assert "plumb-dotnet-linux-x64.zip" in told and "checksum ok" in told
    assert "gpg is not installed, so the signature was not checked" in told, (
        "silence about not checking is worse (dev00-1-1-nfr1)")


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_once_unpacked_the_adapter_is_read_from_the_cache_without_the_host(tmp_path, monkeypatch):
    from plumb.launchers.dotnet import _fetched_dotnet

    release = _release(tmp_path, monkeypatch)
    _no_gpg(tmp_path, monkeypatch)
    _fetched_dotnet("linux-x64", lambda line: None)
    for published in release.iterdir():
        published.unlink()
    said = []
    assert _fetched_dotnet("linux-x64", said.append) == _cached(tmp_path)
    assert said == [], "nothing was fetched, so nothing is said"


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_a_cache_missing_a_file_is_fetched_again(tmp_path, monkeypatch):
    """Half a pair is as broken as none: the runtime loads the collector beside its runtime config,
    and the engine loads the instrumenter by the path its config names relative to itself."""
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch)
    _no_gpg(tmp_path, monkeypatch)
    folder = _fetched_dotnet("linux-x64", lambda line: None)
    (folder / "instrumenter" / "linux-x64" / "PlumbInstrumenter.config").unlink()
    _fetched_dotnet("linux-x64", lambda line: None)
    assert (folder / "instrumenter" / "linux-x64" / "PlumbInstrumenter.config").read_bytes() == b"<config/>"


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_a_zip_that_does_not_match_its_checksum_is_refused_and_nothing_unpacked(tmp_path, monkeypatch):
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch, sums=f"{'a' * 64}  plumb-dotnet-linux-x64.zip\n")
    _no_gpg(tmp_path, monkeypatch)
    with pytest.raises(LaunchFailed, match="checksum"):
        _fetched_dotnet("linux-x64", lambda line: None)
    assert not list((tmp_path / "cache").rglob("*.dll")), "nothing unverified lands in the cache"


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_a_platform_the_release_publishes_no_adapter_for_is_not_built_yet(tmp_path, monkeypatch):
    """`dev00-1-1-sr6`: refused by name as not built yet, with the platforms that are."""
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch)
    _no_gpg(tmp_path, monkeypatch)
    with pytest.raises(LaunchFailed, match=r"not built for osx-x64 yet.*linux-x64"):
        _fetched_dotnet("osx-x64", lambda line: None)
    assert not (tmp_path / "cache").exists()


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_a_zip_lacking_a_file_it_is_read_with_is_refused_and_nothing_unpacked(tmp_path, monkeypatch):
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _fetched_dotnet

    lacking = {k: v for k, v in DOTNET_ZIP.items() if not k.endswith(".config")}
    _release(tmp_path, monkeypatch, lacking)
    _no_gpg(tmp_path, monkeypatch)
    with pytest.raises(LaunchFailed, match="PlumbInstrumenter.config"):
        _fetched_dotnet("linux-x64", lambda line: None)
    assert not list((tmp_path / "cache").rglob("PlumbInstrumenter.so"))


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_an_unreachable_release_names_the_install_and_how_to_repair_it(tmp_path, monkeypatch):
    """`dev00-1-1-ur07`: the URL it could not reach, and where an unpacked copy would be read from —
    a repair the adopter can perform themselves (`dev00-1-1-nfr2`)."""
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch)
    _no_gpg(tmp_path, monkeypatch)
    monkeypatch.setenv("PLUMB_BASE_URL", (tmp_path / "nowhere").as_uri())
    with pytest.raises(LaunchFailed) as refused:
        _fetched_dotnet("linux-x64", lambda line: None)
    assert "nowhere/9.9.9/SHA256SUMS" in str(refused.value)
    assert str(_cached(tmp_path)) in str(refused.value)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gpg is a shell script")
@pytest.mark.proves("dev00-1-1", depth="unit")
def test_the_signature_is_checked_against_the_release_key_when_gpg_can(tmp_path, monkeypatch):
    """`dev00-1-1-nfr1`: the signature runs when it can — matched against the primary key, the last
    field of VALIDSIG, because the signing subkey is meant to rotate."""
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch, signed=True)
    _gpg(tmp_path, monkeypatch)
    said = []
    _fetched_dotnet("linux-x64", said.append)
    assert f"signature ok ({RELEASE_KEY})" in "\n".join(said)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gpg is a shell script")
@pytest.mark.proves("dev00-1-1", depth="unit")
def test_a_signature_that_does_not_verify_is_refused_and_nothing_unpacked(tmp_path, monkeypatch):
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch, signed=True)
    _gpg(tmp_path, monkeypatch, valid=False)
    with pytest.raises(LaunchFailed, match="did NOT verify"):
        _fetched_dotnet("linux-x64", lambda line: None)
    assert not (tmp_path / "cache").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gpg is a shell script")
@pytest.mark.proves("dev00-1-1", depth="unit")
def test_a_signed_release_and_no_copy_of_its_key_is_a_keyring_problem_said_as_that(tmp_path, monkeypatch):
    """As the installer says it: the release is signed and this machine cannot check it, which is
    not the same as a release that failed to verify."""
    from plumb.launch import LaunchFailed
    from plumb.launchers.dotnet import _fetched_dotnet

    _release(tmp_path, monkeypatch, signed=True)
    _gpg(tmp_path, monkeypatch, has_key=False)
    with pytest.raises(LaunchFailed, match=f"(?s)no copy of {RELEASE_KEY}.*gpg --recv-keys {RELEASE_KEY}"):
        _fetched_dotnet("linux-x64", lambda line: None)


@pytest.mark.proves("dev00-1-1", depth="unit")
def test_the_tool_pins_the_key_the_install_docs_publish():
    from plumb.launchers.dotnet import RELEASE_KEY as pinned

    published = (Path(__file__).parents[1] / "docs" / "installing.md").read_text()
    assert pinned == RELEASE_KEY
    assert " ".join([pinned[i:i + 4] for i in range(0, 20, 4)]) in published


# ── the same refusals, reached the way an adopter reaches them: `plumb board` ─────────────────────
#
# The tests above call the fetch directly, which proves the fetch. What an adopter meets is a board
# run that declares the .NET adapter, from an installed artifact, on the first run — so these drive
# `plumb.cli:main` and read what it says and returns. A checkout never fetches (`_archive` is
# nothing there), so the tool is made to believe it is installed and nothing else about it is
# changed: the release is the stand-in `_release` publishes, a directory of files.

def _boarded_as_installed(tmp_path, monkeypatch, capsys, *, rid=None, unreachable=False, **release):
    """Run `plumb board` over a project declaring the .NET adapter, as an installed artifact would,
    against a stand-in release. Returns the exit code and what was said on stderr."""
    from plumb import cli, launch
    from plumb.launch import LaunchFailed

    try:
        here = dotnet_launcher._engine_platform().rid
    except LaunchFailed:
        pytest.skip("this machine is a platform the engine is not shipped for")
    _release(tmp_path, monkeypatch, rid=rid or here, **release)
    if unreachable:
        monkeypatch.setenv("PLUMB_BASE_URL", (tmp_path / "nowhere").as_uri())
    root = tmp_path / "project"
    (root / "tests").mkdir(parents=True)
    (root / "tests" / "Tests.dll").write_bytes(b"")
    (root / "plumb.toml").write_text('adapter = "dotnet"\n[dotnet]\ntests = "tests/Tests.dll"\n')
    installed = tmp_path / "plumb.pyz"
    installed.write_bytes(b"")
    monkeypatch.setattr(dotnet_launcher, "_archive", lambda: installed)
    return here, cli.main(["board", "--project", str(root)]), capsys.readouterr().err


@pytest.mark.proves("dev00-1-1", depth="wiring")
def test_a_board_run_refuses_an_adapter_that_does_not_match_its_checksum(tmp_path, monkeypatch,
                                                                       capsys):
    """`dev00-1-1-nfr1` and `-sr2` as an adopter meets them: the first run that declares the adapter
    fetches it, the checksum fails, the run says so and exits as a board that could not be made, and
    nothing it downloaded is left in the cache."""
    from plumb import cli, launch

    rid = dotnet_launcher._engine_platform().rid
    _no_gpg(tmp_path, monkeypatch)
    _, code, said = _boarded_as_installed(tmp_path, monkeypatch, capsys,
                                          sums=f"{'a' * 64}  plumb-dotnet-{rid}.zip\n")

    assert code == cli.EXIT_CANNOT_BOARD
    assert "does not match its checksum" in said and "nothing unpacked" in said
    assert not list((tmp_path / "cache").rglob("*.dll")), "nothing unverified lands in the cache"


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in gpg is a shell script")
@pytest.mark.proves("dev00-1-1", depth="wiring")
def test_a_board_run_refuses_a_signature_that_does_not_verify(tmp_path, monkeypatch, capsys):
    """`dev00-1-1-ur03`: a signature that fails is refused outright, never read past because the
    checksum alone would have passed."""
    from plumb import cli

    _gpg(tmp_path, monkeypatch, valid=False)
    _, code, said = _boarded_as_installed(tmp_path, monkeypatch, capsys, signed=True)

    assert code == cli.EXIT_CANNOT_BOARD and "did NOT verify" in said
    assert not list((tmp_path / "cache").rglob("*.dll")), "and nothing was unpacked"


@pytest.mark.proves("dev00-1-1", depth="wiring")
def test_a_board_run_names_a_platform_the_release_has_no_adapter_for(tmp_path, monkeypatch, capsys):
    """`dev00-1-1-sr6`: refused as not built yet, naming the platforms that are — and not as a
    failure of the project's own."""
    from plumb import cli

    _no_gpg(tmp_path, monkeypatch)
    here, code, said = _boarded_as_installed(tmp_path, monkeypatch, capsys, rid="plan9-arm64")

    assert code == cli.EXIT_CANNOT_BOARD
    assert f"not built for {here} yet" in said and "plan9-arm64" in said


@pytest.mark.proves("dev00-1-1", depth="wiring")
def test_a_board_run_that_cannot_reach_the_release_names_its_own_install(tmp_path, monkeypatch,
                                                                       capsys):
    """`dev00-1-1-ur07` and `-nfr2`: the fault is the tool's install, said as that, with the URL it
    could not reach and where an unpacked copy would be read from — a repair the adopter can make."""
    from plumb import cli

    _no_gpg(tmp_path, monkeypatch)
    _, code, said = _boarded_as_installed(tmp_path, monkeypatch, capsys, unreachable=True)

    assert code == cli.EXIT_CANNOT_BOARD
    assert "nowhere/9.9.9/SHA256SUMS" in said
    assert str(_cached(tmp_path)) in said

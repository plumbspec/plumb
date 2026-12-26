# Building the .NET adapter

What a machine needs to build the adapter, and to run its own suite against what it built. This is
for whoever builds a release or works on the adapter. An adopter installs none of it: the release
publishes the built adapter, and a first run fetches it (`docs/installing.md`).

The adapter has two parts, built differently:

- **The managed half** — the collector, probe and planner, as `PlumbSpec.Adapter.dll`. Built once, on
  any platform, and the same file everywhere.
- **The instrumenter** — native code the engine loads, published once **per platform**, into
  `build/instrumenter/<rid>/`. A platform's instrumenter is built on that platform, by its own
  builder.

Every builder uses the same SDK. `global.json` pins it exactly and refuses to roll forward, so
`test_every_builder_uses_one_sdk` fails if two platforms could build with different ones.

## Minimum, by platform

| | linux-x64 | win-x64 |
|---|---|---|
| .NET SDK | 10.0.402, as `global.json` pins it | 10.0.402, as `global.json` pins it |
| .NET runtime for the sample's tests | 6.0, the floor | 6.0, the floor |
| Python | 3.9 or newer, with the project installed (`pip install -e ".[dev]"`) | 3.9 or newer, with the project installed |
| goldspec | a checkout beside plumb's (`spec/` imports it) | a checkout beside plumb's |
| NuGet | access to restore the sample's packages, including `Microsoft.CodeCoverage` | access to restore the same packages |
| libxml2 for the engine | built in docker on manylinux2014 — see below | not needed |
| Native linker for the instrumenter | `gcc` — the project asks for it, not clang | the MSVC linker and a Windows SDK: Visual Studio Build Tools with the "Desktop development with C++" workload (NativeAOT's prerequisites, https://aka.ms/nativeaot-prerequisites). Without them `dotnet publish` stops with "Platform linker not found" |
| Anything else | docker, for the libxml2 step | *to be filled from the next Windows build* |

The Windows column was first run on Windows 11 with SDK 10.0.402, which built the managed half and
stopped at the instrumenter's publish for want of the linker row above. Whoever builds there next
should correct this table with what they find, and add what it does not name.

## Build

From the repository root, on the platform being built for:

    dotnet build adapters/dotnet/adapter
    dotnet publish adapters/dotnet/instrumenter -r <rid> -c Release \
        -o adapters/dotnet/build/instrumenter/<rid>

with `<rid>` as `linux-x64` or `win-x64`. On Linux, also:

    docker run --rm -v "$PWD:/w" -w /w quay.io/pypa/manylinux2014_x86_64 \
        sh adapters/dotnet/compat/libxml2.sh adapters/dotnet/build/instrumenter/linux-x64/lib

That step supplies a library Microsoft's engine links and some Linux machines lack
(`dev07-1-3-sr17`). Windows has no equivalent.

The sample's own build is the adopter's step, and the suite does it where it needs it, so there is
nothing to run first. To build it by hand: `dotnet build adapters/dotnet/sample/Tests`.

## Run the adapter's own suite

    python3 -m pytest tests/test_the_dotnet_adapter.py tests/test_dotnet_instrumentation_engine.py

The tests look for the instrumenter of the platform they run on — the same platform the launcher
would pick for a board — in `build/instrumenter/<rid>/`. Where it is not built, or the engine is not
shipped for the platform, they **skip, naming what to build**. A skip is not a pass: the suite has
shown nothing about that platform until it reports passes there.

A platform's adapter is ready to publish when this suite reports passes on that platform, with none
skipped.

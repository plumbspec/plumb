#!/bin/sh
# The libxml2 the .NET adapter carries for the engine (`dev07-1-3-sr17`), built into $1.
#
# Microsoft's CLR Instrumentation Engine links libxml2.so.2 in every Microsoft.CodeCoverage through
# 18.11.1, and a machine without it — Ubuntu 26.04 ships only libxml2.so.16 — skips the engine
# without a word. 2.13 is the last libxml2 with that soname; 2.14 moved to .so.16.
#
# Run where glibc is no newer than the engine's own floor, 2.27, so the copy loads wherever the
# engine does. CI runs it in manylinux2014 (glibc 2.17):
#
#   docker run --rm -v "$PWD:/w" -w /w quay.io/pypa/manylinux2014_x86_64 \
#     sh adapters/dotnet/compat/libxml2.sh adapters/dotnet/build/instrumenter/linux-x64/lib
set -eu

VERSION=2.13.9
SHA256=a2c9ae7b770da34860050c309f903221c67830c86e4a7e760692b803df95143a
# The newest glibc symbol the engine itself asks for, in 17.8 and 17.14.1.
CEILING=2.27

out=$(mkdir -p "$1" && cd "$1" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

curl -fsSL -o libxml2.tar.xz \
  "https://download.gnome.org/sources/libxml2/${VERSION%.*}/libxml2-$VERSION.tar.xz"
echo "$SHA256  libxml2.tar.xz" | sha256sum -c -
tar -xJf libxml2.tar.xz
cd "libxml2-$VERSION"

# Nothing it would link beyond the C library: no zlib, lzma or ICU for a machine to lack in turn.
./configure -q --disable-static --without-python --without-zlib --without-lzma --without-icu \
  --without-http --without-readline --prefix="$work/installed"
make -s -j"$(nproc)"
make -s install

library="$work/installed/lib/libxml2.so.$VERSION"
strip --strip-unneeded "$library"

needed=$(objdump -p "$library" | awk '/NEEDED/ {print $2}' | sort | tr '\n' ' ')
for name in $needed; do
  case "$name" in
    libc.so.6|libm.so.6|libdl.so.2|libpthread.so.0|ld-linux-x86-64.so.2) ;;
    *) echo "libxml2.so.2 links $name, which a machine may lack in turn" >&2; exit 1 ;;
  esac
done
newest=$(objdump -T "$library" | grep -o 'GLIBC_[0-9.]*' | sed 's/GLIBC_//' | sort -uV | tail -1)
if [ "$(printf '%s\n%s\n' "$newest" "$CEILING" | sort -V | tail -1)" != "$CEILING" ]; then
  echo "libxml2.so.2 asks for glibc $newest, newer than the engine's $CEILING — build it where" \
       "glibc is older (see the top of this script)" >&2
  exit 1
fi

cp "$library" "$out/libxml2.so.2"
cp Copyright "$out/libxml2.Copyright"
echo "libxml2 $VERSION -> $out/libxml2.so.2 (needs ${needed}; glibc $newest)"

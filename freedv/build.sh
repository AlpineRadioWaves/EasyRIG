#!/bin/bash
# Fetches and builds what FreeDV needs: build.sh <folder>  -> <folder>/librade.so and <folder>/libradetext.so
# Needs gcc, g++, make, cmake and curl. EASYRIG_OPUS: a copy of Opus 1.6.1, if it cannot be fetched from xiph.org.
set -euo pipefail
RADE=5f4b68214e415e57e5feb0a1db292e0d644e5dae      # github.com/freedv/rade_c, RADE V2
BACKEND=01468cc4dc58e8a07af1451ae51c0504f085f27b   # github.com/freedv/freedv-backend, the callsign
here=$(cd "$(dirname "$0")" && pwd) out=$(mkdir -p "$1" && cd "$1" && pwd) work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fetch() {
  mkdir "$work/$2"
  curl -fL --retry 3 --connect-timeout 20 --speed-limit 500 --speed-time 30 -sS -o "$work/$2.tar.gz" "https://github.com/freedv/$1/archive/$3.tar.gz"
  tar -xzf "$work/$2.tar.gz" -C "$work/$2" --strip-components=1
}
fetch rade_c rade $RADE
fetch freedv-backend backend $BACKEND
cmake -S "$work/rade" -B "$work/build" -DCMAKE_BUILD_TYPE=Release ${EASYRIG_OPUS:+-DOPUS_URL="$EASYRIG_OPUS"}
# The files with the network need half a gigabyte each while they are compiled.
jobs=$(awk -v most="$(nproc)" '/^MemAvailable/ { n = int($2 / 700000); print (n < 1 ? 1 : (n > most ? most : n)) }' /proc/meminfo)
make -C "$work/build" -j"$jobs" rade
cp -L "$work/build/src/librade.so" "$out/librade.so"
# The part that carries the callsign, with small stand-ins for the two headers of the program around it.
mkdir -p "$work/text/util/logging" "$work/text/pipeline"
cp "$work"/backend/src/pipeline/{rade_text.cpp,rade_text.h,ldpc_code.h,HRA_56_56.h} "$work/text/pipeline/"
cp "$here/ulog.h" "$work/text/util/logging/"
cp "$here/audio_spin_mutex.h" "$work/text/util/"
g++ -std=c++20 -O2 -w -fPIC -shared -o "$out/libradetext.so" "$work/text/pipeline/rade_text.cpp"
cp "$work/rade/LICENSE" "$out/LICENSE.rade"
cp "$work/backend/LICENSE" "$out/LICENSE.freedv-backend"

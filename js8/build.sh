#!/bin/bash
# Fetches and builds the modem for JS8: build.sh <folder>  -> <folder>/libjs8.so
# Needs g++, curl, libfftw3-dev and libboost-dev. EASYRIG_JS8: a copy of the source of JS8Call, if it is not to be fetched.
set -euo pipefail
JS8CALL=537e40595b96b817c6a3d9b9def345da3887edc0   # github.com/JS8Call-improved/JS8Call-improved
here=$(cd "$(dirname "$0")" && pwd) out=$(mkdir -p "$1" && cd "$1" && pwd) work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
source=${EASYRIG_JS8:-$work/js8call}
if [ -z "${EASYRIG_JS8:-}" ]; then
  mkdir "$source"
  curl -fL --retry 3 --connect-timeout 20 --speed-limit 500 --speed-time 30 -sS -o "$work/js8call.tar.gz" "https://github.com/JS8Call-improved/JS8Call-improved/archive/$JS8CALL.tar.gz"
  tar -xzf "$work/js8call.tar.gz" -C "$source" --strip-components=1
fi
# Only the decoder and the encoder are wanted, not the part between them that ties them to the window of JS8Call.
awk '/^\/\/ Worker$/ { skip = 1 } /^\/\/ Public Interface - Encoding$/ { skip = 0 } !skip' "$source/JS8_Mode/JS8.cpp" >"$source/JS8_Mode/easyrig.cpp"
cat "$here/modem.cpp" >>"$source/JS8_Mode/easyrig.cpp"
g++ -std=c++20 -O3 -w -fPIC -shared -Wl,-z,defs -fvisibility=hidden -I"$here/qt" -I"$source" -I"$source/JS8_Mode" -o "$out/libjs8.so" "$source/JS8_Mode/easyrig.cpp" "$source/JS8_Mode/FrequencyTracker.cpp" -lfftw3f
cp "$source/LICENSE" "$out/LICENSE.js8call"

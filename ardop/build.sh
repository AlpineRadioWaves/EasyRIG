#!/bin/bash
# Builds the modem for ARDOP: build.sh <folder>  -> <folder>/ardopcf
# Needs gcc, make, xz and libasound2-dev.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd) out=$(mkdir -p "$1" && cd "$1" && pwd) work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
tar -xJf "$here"/ardopcf-*.tar.xz -C "$work"
cd "$work/ardopcf"
# Only programs on this computer may talk to the modem, as it comes the whole network could.
file=src/common/TCPHostInterface.c
sed -i 's/s_addr = INADDR_ANY;/s_addr = htonl(INADDR_LOOPBACK);/' "$file"
[ "$(grep -c 'htonl(INADDR_LOOPBACK)' "$file")" = 2 ] && ! grep -q INADDR_ANY "$file"
# Newer compilers (from gcc 14, Debian 13) refuse a few old-fashioned lines in the part for USB-HID, which EasyRIG does not use.
make -s ardopcf CFLAGS="-g -MMD -std=gnu17 -Wno-error=int-conversion -Wno-error=incompatible-pointer-types -Wno-error=implicit-function-declaration"
strip ardopcf
install -m 755 ardopcf "$out/ardopcf"
cp LICENSE "$out/LICENSE"

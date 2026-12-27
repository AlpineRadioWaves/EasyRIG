#!/usr/bin/env bash
# Builds Pat (https://getpat.io) for Macs with Apple silicon, because its author only offers the
# version for Intel. The source is the published version; only one file of its serial library is
# replaced, by the one next to this script. Needs Go and git, works on Linux and Mac.
# The same Go version gives exactly the same file.
set -euo pipefail

VERSION=1.0.1
COMMIT=2ad31e8fc1f1748ac1b00cac9d88da54e3e0efe2
HERE=$(cd "$(dirname "$0")" && pwd)
WORK=$(mktemp -d)
trap 'chmod -R u+w "$WORK"; rm -rf "$WORK"' EXIT

git clone -q --depth 1 --branch "v$VERSION" https://github.com/la5nta/pat "$WORK/pat"
cd "$WORK/pat"
[ "$(git rev-parse HEAD)" = $COMMIT ] || { echo "This is not the expected source."; exit 1; }
export CGO_ENABLED=0 GOOS=darwin GOARCH=arm64
SERIAL=$(go list -m -f '{{.Dir}}' github.com/albenik/go-serial/v2 2>/dev/null)
[ -n "$SERIAL" ] || SERIAL=$(go mod download -json github.com/albenik/go-serial/v2 | sed -n 's/.*"Dir": "\(.*\)".*/\1/p')
cp -R "$SERIAL" serial
chmod -R u+w serial
cp "$HERE/serial_termsettings_darwin.go" serial/
go mod edit -replace github.com/albenik/go-serial/v2=./serial
go build -trimpath -buildvcs=false -ldflags "-s -w" -o "$WORK/program" .
gzip -9n <"$WORK/program" >"$HERE/pat-$VERSION-arm64.gz"

# The licences of everything that is in the program.
{
  echo "Pat $VERSION and the libraries it is made of"
  go list -deps -f '{{with .Module}}{{.Path}} {{.Version}}|{{if .Replace}}{{.Replace.Dir}}{{else}}{{.Dir}}{{end}}{{end}}' . | sort -u | while IFS='|' read -r name folder; do
    [ -n "$name" ] || continue
    for file in "$folder"/LICENSE* "$folder"/COPYING*; do
      if [ -f "$file" ]; then printf '\n==== %s\n\n' "$name"; cat "$file"; fi
    done
  done
  printf '\n==== Go\n\n'
  cat "$(go env GOROOT)/LICENSE"
} >"$HERE/LICENSES.txt"
go version
if command -v sha256sum >/dev/null; then sha256sum "$HERE/pat-$VERSION-arm64.gz"; else shasum -a 256 "$HERE/pat-$VERSION-arm64.gz"; fi

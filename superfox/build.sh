#!/bin/bash
# Builds the decoder for SuperFox: build.sh <folder>  -> <folder>/sfrx, with "sim" behind it the test transmitter sfoxsim as well.
# Needs gfortran, gcc and libfftw3-dev.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd) out=$(mkdir -p "$1" && cd "$1" && pwd) work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
gcc -O2 -w -I"$here" -c "$here"/*.c
fortran() { gfortran -O2 -w -fno-second-underscore -I. -I"$here" -I/usr/include -c "$here/$1.f90"; }
first="iso_c_utilities crc hashing fftw3mod timer_module qpc_mod packjt packjt77 julian popen_module sfox_mod wavhdr"
for name in $first; do fortran "$name"; done
for file in "$here"/*.f90; do
  name=$(basename "$file" .f90)
  [[ $name != ldpc_* ]] || continue  # only parts of other files
  case " $first ft8_params gtag pfx sfrx sfoxsim " in *" $name "*) continue ;; esac
  fortran "$name"
done
parts=(*.o)
for name in sfrx ${2:+sfoxsim}; do
  fortran "$name"
  gfortran -o "$name" "$name.o" "${parts[@]}" -lfftw3f -lfftw3f_threads -lpthread -lm
  install -m 755 "$name" "$out/$name"
done

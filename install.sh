#!/usr/bin/env bash
# Installs, updates or removes EasyRIG on Raspberry Pi OS, Debian, Ubuntu and Linux Mint.
#
#   sudo bash install.sh                    install or update; settings and logbook stay
#   sudo bash install.sh --testing          the same with the newest untested version
#   sudo bash install.sh --local            install exactly the files next to this script
#   sudo bash install.sh --token            store a GitHub token, only while the repository is private
#   sudo bash install.sh --reset-password   new code for the first login
#   sudo bash install.sh --sdrplay          driver for SDRplay receivers, asks to accept the licence of the maker
#   sudo bash install.sh --system-refresh   look for updates of the operating system
#   sudo bash install.sh --system-upgrade   install them
#   sudo bash install.sh --uninstall        remove the program, keep settings and logbook
#   sudo bash install.sh --uninstall --purge   remove everything, the logbook too
set -euo pipefail

# The folder this script lies in; empty when it comes through a pipe.
HERE=""
if [ -f "${BASH_SOURCE[0]:-}" ]; then HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); fi

REPO=AlpineRadioWaves/EasyRIG
BRANCH=main
BASE=/opt/easyrig
DATA=/var/lib/easyrig
CONF=/etc/easyrig.conf
UNIT=/etc/systemd/system/easyrig.service
UPDATER=/etc/systemd/system/easyrig-update
POWER=/etc/systemd/system/easyrig-power@
TASK=/etc/systemd/system/easyrig-system@
TERMINAL=/etc/systemd/system/easyrig-terminal
STICK=/etc/systemd/system/easyrig-stick
NETWORK=/etc/systemd/system/easyrig-network
NETSTATE=/var/lib/easyrig-network
TOKEN=/etc/easyrig.token
STATE=/run/easyrig-update
RULES=/etc/udev/rules.d/60-easyrig.rules
HAMLIB=4.7.2
SDRPLAY_API=SDRplay_RSP_API-Linux-3.15.2.run
SDRPLAY_SHA=3a97ca764263bbe76fb0f2220e6408942357e8864c19e1408a6d6987af382fe3
SOAPY_SDRPLAY=c7b8ea762cd1a1de7bf8bb7b4f228ceba912ac0b
SOAPY_AIRSPYHF=0b3daf0b47c3c1d0857c873bb184f6a86a37333c
VOACAP=c12a98b348c39f36f2659b8b3aa97b86284c8a1d
HAMLIB_SHA=ae1fcf2dbc80ea0786ea8f047b09399c3f7737d1930442f61a031708ed33e88f

# say "German" "English"
say() { case "${LANG:-}" in de*) printf '%s\n' "$1" ;; *) printf '%s\n' "$2" ;; esac; }
# step word "German" "English"; the web page shows the word while it waits
step() { state "$1"; shift; printf '\n==> '; say "$@"; }
state() { mkdir -p $STATE; echo "$1" >$STATE/state; }
# at 25 40: this much is done, and this much after the next step; for the bar on the web page
at() { mkdir -p $STATE; echo "$1 $2" >$STATE/progress; }
die() { { printf '%s\n%s\n%s\n' "$1" "$2" "${LAST:-}" >$STATE/reason; } 2>/dev/null || true; printf '\n'; say "Abbruch: $1" "Stopped: $2" >&2; exit 1; }

# Keep long output away, but show its end when something goes wrong.
quiet() {
  "$@" >"$TMP/output" 2>&1 </dev/null && return
  tail -n 25 "$TMP/output"
  LAST=$(grep -v '^ *$' "$TMP/output" | tail -n 1) || true
  die "$1 ist fehlgeschlagen, siehe oben." "$1 failed, see above."
}

version() { sed -n 's/^__version__ = "\([0-9.]*\)"$/\1/p' "$1/easyrig/__init__.py" 2>/dev/null || true; }
newer() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -n 1)" = "$1" ]; }

# Fetch the latest version from GitHub into $TMP/app.
download() {
  command -v curl >/dev/null || { quiet apt-get update; quiet apt-get install -y --no-install-recommends curl ca-certificates; }
  # A connection that stands still is given up after half a minute and tried again; at a terminal the progress is shown.
  local options=(-fL --retry 3 --connect-timeout 20 --speed-limit 500 --speed-time 30 -o "$TMP/app.tar.gz") url="https://github.com/$REPO/archive/refs/heads/$BRANCH.tar.gz"
  if [ -s $TOKEN ]; then
    # Through a file, so that the token does not show up in the process list.
    (umask 077; printf 'Authorization: Bearer %s\n' "$(cat $TOKEN)" >"$TMP/header")
    options+=(-H "@$TMP/header")
    url="https://api.github.com/repos/$REPO/tarball/$BRANCH"
  fi
  if [ -t 2 ]; then options+=(-\#); else options+=(-sS); fi
  curl "${options[@]}" "$url" || return 1
  mkdir "$TMP/app"
  tar -xzf "$TMP/app.tar.gz" -C "$TMP/app" --strip-components=1
  [ -n "$(version "$TMP/app")" ] && [ -f "$TMP/app/install.sh" ]
}

check_system() {
  [ "$(uname -s)" = Linux ] || die "EasyRIG läuft nur unter Linux. Zum Ausprobieren am Mac: ./simulation.sh" \
    "EasyRIG needs Linux. To try it on a Mac: ./simulation.sh"
  [ "$(id -u)" = 0 ] || die "Bitte mit sudo starten: sudo bash install.sh" "Please use sudo: sudo bash install.sh"
  { command -v apt-get && command -v systemctl; } >/dev/null ||
    die "Unterstützt werden Raspberry Pi OS, Debian, Ubuntu und Linux Mint." \
      "Supported systems are Raspberry Pi OS, Debian, Ubuntu and Linux Mint."
}

install_packages() {
  step packages "Benötigte Pakete installieren" "Installing the required packages"
  export DEBIAN_FRONTEND=noninteractive
  # The system may be updating itself at this moment, so wait for the lock.
  quiet apt-get -o DPkg::Lock::Timeout=600 update
  quiet apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends python3 python3-aiohttp openssl ca-certificates curl \
    alsa-utils avahi-daemon avahi-utils iproute2
  # For a PACTOR modem over Bluetooth, where the computer has it.
  if [ -d /sys/class/bluetooth ] && ! command -v bluetoothctl >/dev/null; then
    apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends bluez >/dev/null 2>&1 </dev/null || true
  fi
  /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
    die "Dieses System ist zu alt, EasyRIG braucht Python 3.9 oder neuer." "This system is too old, EasyRIG needs Python 3.9 or newer."
}

# External receivers for the spectrum. EasyRIG works without them, so a missing package is no reason to stop.
install_sdr() {
  local module wanted=()
  step packages "Unterstützung für SDR-Empfänger installieren" "Installing the support for SDR receivers"
  for module in python3-numpy python3-pil python3-soapysdr soapysdr-module-{rtlsdr,airspy,airspyhf,hackrf,lms7,bladerf,plutosdr,redpitaya,rfspace,remote}; do
    if [ -n "$(apt-cache madison "$module" 2>/dev/null)" ]; then wanted+=("$module"); fi
  done
  if ! apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends "${wanted[@]}" >"$TMP/output" 2>&1 </dev/null; then
    tail -n 5 "$TMP/output"
    say "Die SDR-Unterstützung ließ sich nicht installieren. Alles andere funktioniert trotzdem." \
      "The SDR support could not be installed. Everything else works anyway."
    return 0
  fi
  # Older systems have no ready-made module for the Airspy HF+.
  if [[ " ${wanted[*]} " != *airspyhf* ]] && [ ! -f $BASE/soapy/airspyhf ] && [ -n "$(apt-cache madison libairspyhf-dev 2>/dev/null)" ]; then
    apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends libairspyhf-dev >/dev/null 2>&1 </dev/null &&
      build_soapy SoapyAirspyHF $SOAPY_AIRSPYHF airspyhf || true
  fi
}

# FT8 and its relatives: only the decoder and the coder of WSJT-X are used, its window is never opened.
install_wsjtx() {
  step packages "Programme für FT8, FT4, JT9, JT65, FST4, Q65 und WSPR installieren" "Installing the programs for FT8, FT4, JT9, JT65, FST4, Q65 and WSPR"
  if apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends wsjtx >"$TMP/output" 2>&1 </dev/null && command -v jt9 >/dev/null; then return 0; fi
  tail -n 5 "$TMP/output"
  say "WSJT-X ließ sich nicht installieren, FT8, FT4, FT2, JT9, JT65, FST4, Q65 und WSPR fehlen daher. Alles andere funktioniert trotzdem." \
    "WSJT-X could not be installed, so FT8, FT4, FT2, JT9, JT65, FST4, Q65 and WSPR are missing. Everything else works anyway."
}

# Signs QSOs for LoTW. Only the library is used, the window of TQSL is never opened.
install_tqsl() {
  step packages "TQSL für den Abgleich mit LoTW installieren" "Installing TQSL for the exchange with LoTW"
  if apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends trustedqsl >"$TMP/output" 2>&1 </dev/null; then return 0; fi
  tail -n 5 "$TMP/output"
  say "TQSL ließ sich nicht installieren, das Senden an LoTW fehlt daher. Alles andere funktioniert trotzdem." \
    "TQSL could not be installed, so sending to LoTW is missing. Everything else works anyway."
}

# The modem for packet radio. Its own service stays off, EasyRIG only starts it for a connection.
install_direwolf() {
  step packages "Programm für Packet Radio installieren" "Installing the program for packet radio"
  if apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends direwolf >"$TMP/output" 2>&1 </dev/null && command -v direwolf >/dev/null; then
    [ -f /etc/direwolf.conf ] || systemctl disable --now direwolf.service >/dev/null 2>&1 || true
    return 0
  fi
  tail -n 5 "$TMP/output"
  say "Direwolf ließ sich nicht installieren, Packet Radio fehlt daher. Alles andere funktioniert trotzdem." \
    "Direwolf could not be installed, so packet radio is missing. Everything else works anyway."
}

# build_soapy repository commit name
build_soapy() {
  apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends g++ make cmake libsoapysdr-dev >"$TMP/output" 2>&1 </dev/null &&
    curl -fL --retry 3 --connect-timeout 20 --speed-limit 500 --speed-time 30 -sS -o "$TMP/$1.tar.gz" "https://github.com/pothosware/$1/archive/$2.tar.gz" &&
    mkdir -p "$TMP/$1/build" && tar -xzf "$TMP/$1.tar.gz" -C "$TMP/$1" --strip-components=1 &&
    cmake -S "$TMP/$1" -B "$TMP/$1/build" -DCMAKE_BUILD_TYPE=Release >"$TMP/output" 2>&1 &&
    make -C "$TMP/$1/build" >"$TMP/output" 2>&1 && make -C "$TMP/$1/build" install >"$TMP/output" 2>&1 &&
    ldconfig && mkdir -p $BASE/soapy && echo "$2" >"$BASE/soapy/$3"
}

# Linux has a driver of its own for the first RSP1 and takes it before that of SDRplay can: it is found, but does not open.
free_sdrplay() {
  local module loaded=no
  printf 'blacklist sdr_msi3101\nblacklist msi001\nblacklist msi2500\n' >/etc/modprobe.d/easyrig-sdrplay.conf
  for module in msi2500 msi001 sdr_msi3101; do
    if grep -q "^$module " /proc/modules; then loaded=yes; modprobe -r $module 2>/dev/null || true; fi
  done
  if [ $loaded = yes ]; then systemctl try-restart sdrplay 2>/dev/null || true; fi
}

# SDRplay only gives its driver to those who accept its licence, so its own installer has to ask.
install_sdrplay() {
  [ -d $BASE/app ] || die "Bitte zuerst EasyRIG installieren." "Please install EasyRIG first."
  { : </dev/tty; } 2>/dev/null || die "Bitte in einem Terminal starten, der Hersteller stellt Fragen." "Please run this in a terminal, the maker asks questions."
  export DEBIAN_FRONTEND=noninteractive
  quiet apt-get -o DPkg::Lock::Timeout=600 update
  install_sdr
  step download "Treiber von SDRplay laden" "Downloading the driver of SDRplay"
  curl -fL --retry 3 --connect-timeout 20 --speed-limit 500 --speed-time 30 -sS -o "$TMP/$SDRPLAY_API" "https://www.sdrplay.com/software/$SDRPLAY_API" ||
    die "Der Treiber ließ sich nicht laden. Es gibt ihn auch auf https://www.sdrplay.com/api/" "The driver could not be downloaded. It is also available at https://www.sdrplay.com/api/"
  echo "$SDRPLAY_SHA  $TMP/$SDRPLAY_API" | sha256sum -c --quiet - || die "Der Download ist beschädigt oder neu." "The download is damaged or new."
  say "Jetzt fragt SDRplay nach der Lizenz. Bitte lesen und bestätigen." "SDRplay now asks about its licence. Please read and confirm it."
  chmod +x "$TMP/$SDRPLAY_API"
  "$TMP/$SDRPLAY_API" </dev/tty || die "Der Treiber von SDRplay wurde nicht installiert." "The driver of SDRplay was not installed."
  step install "SDRplay mit EasyRIG verbinden" "Connecting SDRplay to EasyRIG"
  free_sdrplay
  build_soapy SoapySDRPlay3 $SOAPY_SDRPLAY sdrplay || { tail -n 25 "$TMP/output"; die "Das ist fehlgeschlagen, siehe oben." "That failed, see above."; }
  systemctl restart easyrig
  say "Fertig. Das SDR lässt sich jetzt unter Einstellungen, Audio und Spektrum auswählen." \
    "Done. The SDR can now be chosen in the settings under Audio and spectrum."
}

install_hamlib() {
  [ "$(cat $BASE/hamlib/.version 2>/dev/null || true)" = $HAMLIB ] && return
  step hamlib "Hamlib $HAMLIB für die Transceiver bauen. Auf einem Raspberry Pi dauert das einige Minuten." \
    "Building Hamlib $HAMLIB for the transceivers. This takes several minutes on a Raspberry Pi."
  quiet apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends gcc make libc6-dev libusb-1.0-0-dev pkg-config
  curl -fL --retry 3 --connect-timeout 20 --speed-limit 500 --speed-time 30 -sS -o "$TMP/hamlib.tar.gz" \
    "https://github.com/Hamlib/Hamlib/releases/download/$HAMLIB/hamlib-$HAMLIB.tar.gz"
  echo "$HAMLIB_SHA  $TMP/hamlib.tar.gz" | sha256sum -c --quiet - ||
    die "Der Hamlib-Download ist beschädigt. Bitte noch einmal starten." "The Hamlib download is damaged. Please try again."
  tar -xzf "$TMP/hamlib.tar.gz" -C "$TMP"
  cd "$TMP/hamlib-$HAMLIB"
  quiet ./configure --prefix=$BASE/hamlib --disable-static --disable-winradio --without-cxx-binding
  quiet make -j"$(nproc)"
  quiet make install
  cd /
  echo $HAMLIB >$BASE/hamlib/.version
}

# Pat carries the mail of Winlink. If it is missing here, EasyRIG tries again with the first connection.
install_pat() {
  step packages "Programm für Winlink installieren" "Installing the program for Winlink"
  if ! (cd "$HERE" && /usr/bin/python3 -B -m easyrig.pat $BASE/pat) >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    say "Pat ließ sich nicht laden. Alles andere funktioniert trotzdem." "Pat could not be downloaded. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/pat
  chmod -R u=rwX,go=rX $BASE/pat
}

# The modem for ARDOP, see ardop/README.md.
install_ardop() {
  local source=$HERE/ardop mark
  [ -f "$source/build.sh" ] || return 0
  mark=$(cat "$source"/* | sha256sum | cut -d' ' -f1)
  [ "$(cat $BASE/ardop/.version 2>/dev/null || true)" = "$mark" ] && return
  step packages "Modem für ARDOP bauen" "Building the modem for ARDOP"
  rm -rf $BASE/ardop.new
  if ! { apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends gcc make libc6-dev xz-utils libasound2-dev </dev/null &&
    bash "$source/build.sh" $BASE/ardop.new; } >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    rm -rf $BASE/ardop.new
    say "Das Modem für ARDOP ließ sich nicht bauen, in WINLINK fehlt ARDOP daher. Alles andere funktioniert trotzdem." \
      "The modem for ARDOP could not be built, so ARDOP is missing in WINLINK. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/ardop.new
  chmod -R u=rwX,go=rX $BASE/ardop.new
  echo "$mark" >$BASE/ardop.new/.version
  rm -rf $BASE/ardop
  mv $BASE/ardop.new $BASE/ardop
}

# The library of FTDI for the spectrum of the Yaesu FT-710 over USB. Everybody gets it, the radio may come later.
install_ft4222() {
  step packages "Spektrum des Yaesu FT-710 über USB vorbereiten" "Preparing the spectrum of the Yaesu FT-710 over USB"
  if ! { apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends libstdc++6 </dev/null &&
    (cd "$HERE" && /usr/bin/python3 -B -m easyrig.scopeusb --install $BASE/ft4222); } >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    say "Das Spektrum des FT-710 über USB ließ sich nicht vorbereiten. Alles andere funktioniert trotzdem." "The spectrum of the FT-710 over USB could not be prepared. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/ft4222
  chmod -R u=rwX,go=rX $BASE/ft4222
}

# The modem for VARA HF and VARA FM. It wants the library of PulseAudio, but not the service.
install_xara() {
  step packages "Programm für VARA HF und VARA FM installieren" "Installing the program for VARA HF and VARA FM"
  if ! { apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends libpulse0 </dev/null &&
    (cd "$HERE" && /usr/bin/python3 -B -m easyrig.vara $BASE/xara) && $BASE/xara/xara-* --version; } >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    say "Das VARA-Modem ließ sich nicht installieren. Alles andere funktioniert trotzdem." "The VARA modem could not be installed. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/xara
  chmod -R u=rwX,go=rX $BASE/xara
}

# The propagation forecast that tells which stations of Winlink are within reach.
install_voacap() {
  [ "$(cat $BASE/voacap/.version 2>/dev/null || true)" = $VOACAP ] && return
  step packages "Programm für die Ausbreitungsvorhersage bauen" "Building the program for the propagation forecast"
  if ! { apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends gfortran make libc6-dev </dev/null &&
    curl -fL --retry 3 --connect-timeout 20 --speed-limit 500 --speed-time 30 -sS -o "$TMP/voacap.tar.gz" "https://github.com/jawatson/voacapl/archive/$VOACAP.tar.gz" &&
    mkdir -p "$TMP/voacap" && tar -xzf "$TMP/voacap.tar.gz" -C "$TMP/voacap" --strip-components=1 &&
    (cd "$TMP/voacap" && ./configure --prefix=$BASE/voacap.new && make && make install) && $BASE/voacap.new/bin/voacapl --version; } >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    rm -rf $BASE/voacap.new
    say "VOACAP ließ sich nicht bauen, bei den Stationen von Winlink fehlt daher die Wahrscheinlichkeit. Alles andere funktioniert trotzdem." \
      "VOACAP could not be built, so the stations of Winlink have no probability. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/voacap.new
  chmod -R u=rwX,go=rX $BASE/voacap.new
  echo $VOACAP >$BASE/voacap.new/.version
  rm -rf $BASE/voacap
  mv $BASE/voacap.new $BASE/voacap
}

# Reads the signal of a SuperFox. The source comes with EasyRIG, see superfox/README.md.
install_superfox() {
  local source=$HERE/superfox mark
  [ -f "$source/build.sh" ] || return 0
  mark=$(cat "$source"/* | sha256sum | cut -d' ' -f1)
  [ "$(cat $BASE/superfox/.version 2>/dev/null || true)" = "$mark" ] && return
  step packages "Decoder für SuperFox bauen" "Building the decoder for SuperFox"
  rm -rf $BASE/superfox.new
  if ! { apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends gfortran gcc libc6-dev libfftw3-dev </dev/null &&
    bash "$source/build.sh" $BASE/superfox.new; } >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    rm -rf $BASE/superfox.new
    say "Der Decoder für SuperFox ließ sich nicht bauen, SuperHound fehlt daher. Alles andere funktioniert trotzdem." \
      "The decoder for SuperFox could not be built, so SuperHound is missing. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/superfox.new
  chmod -R u=rwX,go=rX $BASE/superfox.new
  echo "$mark" >$BASE/superfox.new/.version
  rm -rf $BASE/superfox
  mv $BASE/superfox.new $BASE/superfox
}

# Digital voice, see freedv/README.md.
install_freedv() {
  local source=$HERE/freedv mark
  [ -f "$source/build.sh" ] || return 0
  mark=$(cat "$source"/* | sha256sum | cut -d' ' -f1)
  [ "$(cat $BASE/freedv/.version 2>/dev/null || true)" = "$mark" ] && return
  step packages "FreeDV bauen, das dauert ein paar Minuten" "Building FreeDV, this takes some minutes"
  rm -rf $BASE/freedv.new
  if ! { apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends gcc g++ libc6-dev make cmake curl </dev/null &&
    bash "$source/build.sh" $BASE/freedv.new; } >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    rm -rf $BASE/freedv.new
    say "FreeDV ließ sich nicht bauen, der Tab FREEDV empfängt daher nichts. Alles andere funktioniert trotzdem." \
      "FreeDV could not be built, so the page FREEDV receives nothing. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/freedv.new
  chmod -R u=rwX,go=rX $BASE/freedv.new
  echo "$mark" >$BASE/freedv.new/.version
  rm -rf $BASE/freedv
  mv $BASE/freedv.new $BASE/freedv
}

# The modem for JS8, see js8/README.md.
install_js8() {
  local source=$HERE/js8 mark
  [ -f "$source/build.sh" ] || return 0
  mark=$(find "$source" -type f | LC_ALL=C sort | xargs -d '\n' cat | sha256sum | cut -d' ' -f1)
  [ "$(cat $BASE/js8/.version 2>/dev/null || true)" = "$mark" ] && return
  step packages "Modem für JS8 bauen, das dauert ein paar Minuten" "Building the modem for JS8, this takes some minutes"
  rm -rf $BASE/js8.new
  if ! { apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends g++ libc6-dev curl libfftw3-dev libboost-dev </dev/null &&
    bash "$source/build.sh" $BASE/js8.new; } >"$TMP/output" 2>&1; then
    tail -n 3 "$TMP/output"
    rm -rf $BASE/js8.new
    say "Das Modem für JS8 ließ sich nicht bauen, der Tab JS8 funktioniert daher nicht. Alles andere funktioniert trotzdem." \
      "The modem for JS8 could not be built, so the page JS8 does not work. Everything else works anyway."
    return 0
  fi
  chown -R root:root $BASE/js8.new
  chmod -R u=rwX,go=rX $BASE/js8.new
  echo "$mark" >$BASE/js8.new/.version
  rm -rf $BASE/js8
  mv $BASE/js8.new $BASE/js8
}

# The modems and the programs for the digital modes: the part of install_..., what it is for.
MODEMS=("wsjtx|FT8, FT4, JT9, JT65, FST4, Q65, WSPR" "js8|JS8call" "freedv|FreeDV" "superfox|SuperFox" "pat|Winlink (Pat)" "xara|VARA HF, VARA FM" "ardop|ARDOP" "direwolf|Packet Radio (Direwolf)")
MISSING=()

# there name: is this one installed, and does it start? Asks the programs themselves, because a file alone says little.
there() {
  local name lib
  case $1 in
    wsjtx) for name in jt9 ft8code ft4code jt9code jt65code q65code wsprd wsprcode fst4sim; do command -v $name >/dev/null || return 1; done ;;
    direwolf) command -v direwolf >/dev/null ;;
    pat) "$(echo $BASE/pat/pat-*)" version >/dev/null 2>&1 </dev/null ;;
    xara) "$(echo $BASE/xara/xara-*)" --version >/dev/null 2>&1 </dev/null ;;
    ardop) [ -x $BASE/ardop/ardopcf ] && [[ $(ldd $BASE/ardop/ardopcf) != *"not found"* ]] ;;
    superfox) [ -x $BASE/superfox/sfrx ] && [[ $(ldd $BASE/superfox/sfrx) != *"not found"* ]] ;;
    js8 | freedv)
      for lib in $BASE/"$1"/*.so; do /usr/bin/python3 -c 'import ctypes, sys; ctypes.CDLL(sys.argv[1])' "$lib" 2>/dev/null || return 1; done ;;
  esac
}

# What did not work the first time, mostly because of the network, is tried twice more. What is still missing then is named at the end.
retry_modems() {
  local entry round
  for round in 1 2 3; do
    MISSING=()
    for entry in "${MODEMS[@]}"; do there "${entry%%|*}" || MISSING+=("$entry"); done
    if [ ${#MISSING[@]} = 0 ] || [ $round = 3 ]; then return 0; fi
    printf '\n'
    say "Es fehlt noch: $(names). Neuer Versuch in $((round * 20)) Sekunden." "Still missing: $(names). Trying again in $((round * 20)) seconds."
    sleep $((round * 20))
    apt-get -o DPkg::Lock::Timeout=600 update >/dev/null 2>&1 </dev/null || true
    for entry in "${MISSING[@]}"; do "install_${entry%%|*}"; done
  done
}
names() { printf '%s\n' "${MISSING[@]#*|}" | paste -sd ';' | sed 's/;/; /g'; }

show_modems() {
  local entry
  printf '\n'
  say " Modems und Programme für die digitalen Betriebsarten:" " Modems and programs for the digital modes:"
  for entry in "${MODEMS[@]}"; do
    if [[ " ${MISSING[*]} " == *"$entry"* ]]; then say "   FEHLT        ${entry#*|}" "   MISSING      ${entry#*|}"; else say "   installiert  ${entry#*|}" "   installed    ${entry#*|}"; fi
  done
  if [ ${#MISSING[@]} != 0 ]; then
    printf '\n'
    say " Der Grund steht weiter oben. Das Fehlende nachholen mit:" " The reason is shown further up. To install what is missing:"
    printf '   sudo bash %s/install.sh\n' $BASE
  fi
}

install_app() {
  step install "EasyRIG installieren" "Installing EasyRIG"
  local here=$HERE
  rm -rf $BASE/app.new
  mkdir -p $BASE/app.new
  cp -R "$here/easyrig" "$here/LICENSE" $BASE/app.new/
  cp "$here/install.sh" $BASE/install.sh.new
  mv $BASE/install.sh.new $BASE/install.sh
  find $BASE/app.new -name __pycache__ -prune -exec rm -rf {} +
  chown -R root:root $BASE/app.new
  chmod -R u=rwX,go=rX $BASE/app.new
  /usr/bin/python3 -m compileall -q $BASE/app.new

  id easyrig >/dev/null 2>&1 || useradd --system --home-dir $DATA --no-create-home --shell /usr/sbin/nologin easyrig
  usermod -aG dialout,audio,plugdev,video easyrig # video: webcams
  if getent group bluetooth >/dev/null; then usermod -aG bluetooth easyrig; fi
  install -d -o easyrig -g easyrig -m 700 $DATA

  # ModemManager takes USB serial adapters for modems and disturbs the CAT connection.
  mkdir -p "${RULES%/*}"
  cat >$RULES <<'EOF'
SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", ATTRS{idVendor}=="0403", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", ATTRS{idVendor}=="067b", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ENV{ID_MM_DEVICE_IGNORE}="1"
# SDR receivers: RTL-SDR, Airspy, Airspy HF+, HackRF, LimeSDR, bladeRF, Pluto, SDRplay
SUBSYSTEM=="usb", ATTR{idVendor}=="0bda", ATTR{idProduct}=="283[28]", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="usb", ATTR{idVendor}=="1d50", ATTR{idProduct}=="60a1|6089|604b|cc15|6108", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="usb", ATTR{idVendor}=="03eb", ATTR{idProduct}=="800c", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="usb", ATTR{idVendor}=="0403", ATTR{idProduct}=="601f", GROUP="plugdev", MODE="0660"
# The spectrum of the Yaesu FT-710
SUBSYSTEM=="usb", ATTR{idVendor}=="0403", ATTR{idProduct}=="601c", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="usb", ATTR{idVendor}=="2cf0", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="usb", ATTR{idVendor}=="0456", ATTR{idProduct}=="b673", GROUP="plugdev", MODE="0660"
SUBSYSTEM=="usb", ATTR{idVendor}=="1df7", GROUP="plugdev", MODE="0660"
EOF
  udevadm control --reload 2>/dev/null || true
  udevadm trigger --subsystem-match=tty 2>/dev/null || true
  udevadm trigger --subsystem-match=usb --action=change 2>/dev/null || true

  cat >$UNIT <<EOF
[Unit]
Description=EasyRIG remote station
Documentation=https://github.com/$REPO
Wants=network-online.target
After=network-online.target sound.target avahi-daemon.service

[Service]
EnvironmentFile=$CONF
# The web page asks for an update by creating this file, see easyrig-update.path.
Environment=EASYRIG_UPDATE=/run/easyrig/update
# The same way for restart and power off, see easyrig-power@.path.
Environment=EASYRIG_SYSTEM=/run/easyrig
Environment=EASYRIG_NETWORK=$NETSTATE
Environment=EASYRIG_PAT=$BASE/pat
Environment=EASYRIG_XARA=$BASE/xara
Environment=EASYRIG_ARDOP=$BASE/ardop
Environment=EASYRIG_FT4222=$BASE/ft4222
Environment=EASYRIG_VOACAP=$BASE/voacap
RuntimeDirectory=easyrig
WorkingDirectory=$BASE/app
ExecStart=/usr/bin/python3 -m easyrig --data $DATA --https-port \${HTTPS_PORT} --http-port \${HTTP_PORT}
User=easyrig
Group=easyrig
Restart=always
RestartSec=5
# If the server does not give a sign of life for so long it is stuck, and starts again.
WatchdogSec=120
NotifyAccess=main
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
StateDirectory=easyrig
StateDirectoryMode=0700
UMask=0077
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK AF_BLUETOOTH

[Install]
WantedBy=multi-user.target
EOF

  cat >$UPDATER.path <<EOF
[Unit]
Description=Waits for an update request from the EasyRIG web page

[Path]
PathExists=/run/easyrig/update

[Install]
WantedBy=multi-user.target
EOF
  cat >$UPDATER.service <<EOF
[Unit]
Description=EasyRIG update
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/bash $BASE/install.sh
EOF

  # Restart and power off: the name after the @ is the command, only the two enabled below exist.
  cat >"${POWER}.path" <<EOF
[Unit]
Description=Waits for the request to %i from the EasyRIG web page

[Path]
PathExists=/run/easyrig/%i

[Install]
WantedBy=multi-user.target
EOF
  cat >"${POWER}.service" <<EOF
[Unit]
Description=EasyRIG: %i

[Service]
Type=oneshot
ExecStartPre=/bin/rm -f /run/easyrig/%i
ExecStart=/bin/systemctl %i
EOF

  # Updates of the operating system, asked for in the same way.
  cat >"${TASK}.path" <<EOF
[Unit]
Description=Waits for the request to %i the system from the EasyRIG web page

[Path]
PathExists=/run/easyrig/%i

[Install]
WantedBy=multi-user.target
EOF
  cat >"${TASK}.service" <<EOF
[Unit]
Description=EasyRIG: %i the packages of the system
Wants=network-online.target
After=network-online.target

[Service]
Type=oneshot
ExecStart=/bin/bash $BASE/install.sh --system-%i
EOF

  # The daily copy goes to a USB stick too, if there is one. Only this program may mount it, and only for a moment.
  cat >$STICK.path <<EOF
[Unit]
Description=Waits until EasyRIG has a copy for the USB stick

[Path]
PathExists=/run/easyrig/stick

[Install]
WantedBy=multi-user.target
EOF
  cat >$STICK.service <<EOF
[Unit]
Description=EasyRIG: copy settings and logbooks to a USB stick

[Service]
Type=oneshot
ExecStartPre=/bin/rm -f /run/easyrig/stick
ExecStartPre=/bin/mkdir -p $STATE
ExecStart=/usr/bin/python3 -I $BASE/app/easyrig/stick.py $DATA/backup/stick $STATE/stick
TimeoutStartSec=30min
PrivateMounts=yes
ProtectSystem=strict
ReadWritePaths=/run
ProtectHome=yes
PrivateNetwork=yes
NoNewPrivileges=yes
EOF

  # Another address or name for this computer. What the web page wants is checked again by network.py,
  # and after a restart without confirmation the old address comes back.
  cat >$NETWORK.path <<EOF
[Unit]
Description=Waits for a change of the network from the EasyRIG web page

[Path]
PathExists=/run/easyrig/network

[Install]
WantedBy=multi-user.target
EOF
  cat >$NETWORK.service <<EOF
[Unit]
Description=EasyRIG: change address or name of this computer

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I $BASE/app/easyrig/network.py /run/easyrig $NETSTATE
KillMode=process
TimeoutStartSec=15min
ProtectHome=yes
PrivateTmp=yes
EOF
  cat >$NETWORK-boot.service <<EOF
[Unit]
Description=EasyRIG: undo a change of the network that nobody has confirmed
After=NetworkManager.service
Before=network-online.target
ConditionPathExists=$NETSTATE/undo.json

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I $BASE/app/easyrig/network.py --boot $NETSTATE
KillMode=process

[Install]
WantedBy=multi-user.target
EOF

  # The terminal: only EasyRIG may connect, and then the login of this system asks for name and password.
  cat >$TERMINAL.socket <<EOF
[Unit]
Description=Terminal for the EasyRIG web page

[Socket]
ListenStream=/run/easyrig-terminal.sock
SocketUser=easyrig
SocketMode=0600
Accept=yes
MaxConnections=5

[Install]
WantedBy=sockets.target
EOF
  cat >"$TERMINAL@.service" <<EOF
[Unit]
Description=Terminal session of the EasyRIG web page
CollectMode=inactive-or-failed

[Service]
ExecStart=/usr/bin/python3 -I $BASE/app/easyrig/terminal.py
StandardInput=socket
StandardError=journal
EOF
}

# Keep a token for the private repository. It only needs read access to the contents.
set_token() {
  local token
  say "GitHub-Token eingeben (nur Leserecht auf $REPO). Leer lassen löscht den gespeicherten." \
    "Enter the GitHub token (read access to $REPO only). Leave empty to delete the stored one."
  read -rs token </dev/tty
  if [ -z "$token" ]; then
    rm -f $TOKEN
    say "Kein Token gespeichert." "No token stored."
    return
  fi
  id easyrig >/dev/null 2>&1 || die "Bitte zuerst EasyRIG installieren." "Please install EasyRIG first."
  (umask 077; printf '%s\n' "$token" >$TOKEN)
  chown root:easyrig $TOKEN
  chmod 640 $TOKEN
  say "Token gespeichert." "Token stored."
}

busy() { [ -n "$(ss -Hltn "sport = :$1")" ]; }

choose_ports() {
  [ -f $CONF ] && return
  local https=443 http=80
  if busy 443; then
    https=8443
    busy 8443 && die "Die Ports 443 und 8443 sind beide belegt." "Ports 443 and 8443 are both in use."
  fi
  if busy 80; then http=8080; busy 8080 && http=0; fi
  printf '# Ports of the EasyRIG web page. HTTP only redirects to HTTPS, 0 turns it off.\n# After a change: sudo systemctl restart easyrig\nHTTPS_PORT=%s\nHTTP_PORT=%s\n' $https $http >$CONF
  chmod 644 $CONF
}

start_app() {
  step start "EasyRIG starten" "Starting EasyRIG"
  rm -rf $BASE/app.old
  if [ -d $BASE/app ]; then mv $BASE/app $BASE/app.old; fi
  mv $BASE/app.new $BASE/app
  systemctl daemon-reload
  systemctl enable -q easyrig
  systemctl enable -q --now easyrig-update.path easyrig-power@reboot.path easyrig-power@poweroff.path easyrig-system@refresh.path easyrig-system@upgrade.path easyrig-stick.path easyrig-network.path easyrig-terminal.socket
  systemctl enable -q easyrig-network-boot.service
  systemctl restart easyrig
  if ! wait_ready; then
    journalctl -u easyrig -n 20 --no-pager || true
    if [ -d $BASE/app.old ]; then
      rm -rf $BASE/app
      mv $BASE/app.old $BASE/app
      systemctl restart easyrig
      die "Die neue Version startet nicht. Die bisherige läuft wieder." "The new version does not start. The previous one is running again."
    fi
    die "EasyRIG startet nicht. Die Meldungen darüber zeigen den Grund." "EasyRIG does not start. The messages above show why."
  fi
  rm -rf $BASE/app.old
}

wait_ready() {
  local _
  for _ in $(seq 60); do
    # Checked against EasyRIG's own certificate authority.
    curl -fsS -m 3 --noproxy '*' --cacert $DATA/tls/ca.crt -o /dev/null "https://localhost:$(port)/api/me" 2>/dev/null && return 0
    sleep 1
  done
  return 1
}

port() { sed -n 's/^HTTPS_PORT=//p' $CONF; }
app() { (cd $BASE/app && runuser -u easyrig -- /usr/bin/python3 -m easyrig --data $DATA "$@"); }

show_result() {
  local suffix="" code address
  [ "$(port)" = 443 ] || suffix=":$(port)"
  code=$(app --setup-code)
  printf '\n============================================================\n'
  say " EasyRIG läuft. Im Browser öffnen:" " EasyRIG is running. Open in the browser:"
  printf '\n   https://easyrig.local%s\n' "$suffix"
  for address in $(ip -4 -o addr show scope global | awk '{ sub("/.*", "", $4); print $4 }'); do
    printf '   https://%s%s\n' "$address" "$suffix"
  done
  if [[ $code =~ ^[0-9]{6}$ ]]; then
    printf '\n'
    say " Code für die erste Anmeldung: $code" " Code for the first login: $code"
  fi
  printf '\n'
  say " Beim ersten Aufruf warnt der Browser, weil das Zertifikat von
 EasyRIG selbst stammt. In den Einstellungen gibt es die Datei,
 mit der die Warnung verschwindet." " The browser warns on the first visit because EasyRIG issued the
 certificate itself. The settings page offers the file that
 makes the warning go away."
  show_modems
  printf '============================================================\n'
  if command -v ufw >/dev/null && [[ $(LC_ALL=C ufw status 2>/dev/null) == "Status: active"* ]]; then
    say "Die Firewall ist aktiv. Zugriff erlauben mit: sudo ufw allow $(port)/tcp" \
      "The firewall is active. To allow access: sudo ufw allow $(port)/tcp"
  fi
}

# apt tells on file descriptor 3 how far it is; for the bar on the web page. track from middle to: percent for loading and installing
track() {
  local kind _ percent
  while IFS=: read -r kind _ percent _; do
    percent=${percent%%.*}
    [[ $percent =~ ^[0-9]+$ ]] || continue
    case $kind in
      dlstatus) percent=$(($1 + percent * ($2 - $1) / 100)) ;;
      pmstatus) percent=$(($2 + percent * ($3 - $2) / 100)) ;;
      *) continue ;;
    esac
    echo "$percent $percent" >$STATE/sysprogress
  done
}

# The web page reads what this writes to $STATE. Configuration files somebody has changed stay as they are.
update_system() {
  local options=(-o DPkg::Lock::Timeout=600 -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold) log=$STATE/system.log good=yes
  mkdir -p $STATE
  rm -f "/run/easyrig/$1"
  if [ "$1" = upgrade ]; then echo "0 15" >$STATE/sysprogress; else echo "0 90" >$STATE/sysprogress; fi
  echo "$1" >$STATE/system
  export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l LC_ALL=C
  apt-get "${options[@]}" update 2>&1 </dev/null | tee $log || good=no
  if [ $good = yes ] && [ "$1" = upgrade ]; then
    echo "15 15" >$STATE/sysprogress
    apt-get "${options[@]}" -o APT::Status-Fd=3 -y --with-new-pkgs upgrade 3> >(track 15 45 97) 2>&1 </dev/null | tee $log || good=no
  fi
  if [ $good = yes ]; then
    { apt-get -s --with-new-pkgs upgrade 2>/dev/null || true; } | grep -c '^Inst ' >$STATE/packages || true
    echo "done" >$STATE/system
  else
    echo failed >$STATE/system
    exit 1
  fi
}

reset_password() {
  [ -d $BASE/app ] || die "EasyRIG ist nicht installiert." "EasyRIG is not installed."
  systemctl stop easyrig
  app --reset-password >/dev/null
  systemctl start easyrig
  wait_ready || die "EasyRIG startet nicht." "EasyRIG does not start."
  show_result
}

uninstall() {
  systemctl disable --now easyrig-update.path easyrig-power@reboot.path easyrig-power@poweroff.path easyrig-system@refresh.path easyrig-system@upgrade.path easyrig-stick.path easyrig-network.path easyrig-network-boot.service easyrig-terminal.socket easyrig 2>/dev/null || true
  rm -rf $BASE $UNIT $UPDATER.path $UPDATER.service "${POWER}.path" "${POWER}.service" "${TASK}.path" "${TASK}.service" $STICK.path $STICK.service $NETWORK.path $NETWORK.service $NETWORK-boot.service $NETSTATE $TERMINAL.socket "$TERMINAL@.service" $RULES $STATE /etc/modprobe.d/easyrig-sdrplay.conf
  systemctl daemon-reload
  if [ "$1" = yes ]; then
    rm -rf $DATA $CONF $TOKEN
    userdel easyrig 2>/dev/null || true
    say "EasyRIG wurde samt Einstellungen und Logbuch entfernt." "EasyRIG was removed, including settings and logbook."
  else
    say "EasyRIG wurde entfernt. Einstellungen und Logbuch liegen weiter in $DATA." \
      "EasyRIG was removed. Settings and logbook are still in $DATA."
  fi
}

main() {
  local action=install purge=no source=auto arg
  for arg in "$@"; do
    case "$arg" in
      --uninstall) action=uninstall ;;
      --purge) purge=yes ;;
      --reset-password) action=reset ;;
      --token) action=token ;;
      --sdrplay) action=sdrplay ;;
      --system-refresh) action=refresh ;;
      --system-upgrade) action=upgrade ;;
      --local) source=local ;;
      --testing) BRANCH=testing ;;
      *) die "Unbekannte Option: $arg" "Unknown option: $arg" ;;
    esac
  done
  if [ $purge = yes ] && [ $action != uninstall ]; then die "--purge gehört zu --uninstall." "--purge belongs to --uninstall."; fi
  check_system
  cd /
  case $action in
    uninstall) uninstall $purge; return ;;
    reset) reset_password; return ;;
    token) set_token; return ;;
    refresh | upgrade) update_system $action; return ;;
  esac
  # The web page may ask for the untested version. Nothing else in this file counts.
  if [ -f /run/easyrig/update ] && [ "$(head -c 20 /run/easyrig/update)" = testing ]; then BRANCH=testing; fi
  rm -f /run/easyrig/update # the request from the web page, if there was one
  TMP=$(mktemp -d)
  ACTION=$action
  trap 'finish $?' EXIT
  # The web page looks whether this process still runs; whatever else is in $STATE may be left over.
  mkdir -p $STATE
  echo $$ >$STATE/pid
  if [ $action = install ]; then carry_on; fi
  rm -f $STATE/reason
  if [ $action = sdrplay ]; then install_sdrplay; state "done"; return; fi
  local mine installed
  mine=$(version "$HERE")
  installed=$(version $BASE/app)
  if [ $source = auto ] && { [ -z "$mine" ] || { [ -n "$installed" ] && ! newer "$mine" "$installed"; }; }; then
    # Started with curl, by the web page or from an old folder: get the latest version and let its own
    # installer do the work, because it knows what that version needs.
    at 3 12
    step download "Neueste Version laden" "Downloading the latest version"
    if download; then
      bash "$TMP/app/install.sh" --local
      return
    fi
    say "EasyRIG ließ sich nicht von GitHub laden. Ist das Repository privat, hilft: sudo bash $BASE/install.sh --token" \
      "EasyRIG could not be downloaded from GitHub. If the repository is private: sudo bash $BASE/install.sh --token" >&2
    [ -n "$mine" ] && [ "$mine" = "$installed" ] || die "Es wurde nichts verändert." "Nothing was changed."
    say "Es werden die Dateien aus diesem Ordner verwendet." "Using the files in this folder instead."
  fi
  [ -n "$mine" ] || die "Neben dem Script fehlt der Ordner easyrig." "The folder easyrig is missing next to the script."
  if [ -n "$installed" ]; then
    printf '\n'
    if [ "$installed" = "$mine" ]; then
      say "EasyRIG $mine wird neu eingerichtet." "Setting up EasyRIG $mine again."
    else
      say "Update: EasyRIG $installed wird zu $mine." "Update: EasyRIG $installed becomes $mine."
    fi
  fi
  at 12 25
  install_packages
  mkdir -p $BASE
  at 25 35
  install_sdr
  install_ft4222
  if [ -f $BASE/soapy/sdrplay ]; then free_sdrplay; fi
  at 35 45
  install_wsjtx
  at 45 50
  install_direwolf
  install_tqsl
  at 50 55
  install_pat
  at 55 60
  install_xara
  install_ardop
  at 60 64
  install_voacap
  install_superfox
  install_freedv
  install_js8
  retry_modems
  at 64 88
  install_hamlib
  at 88 92
  install_app
  choose_ports
  at 92 99
  start_app
  state "done"
  show_result
}

# The terminal may be that of the web page, and it closes when EasyRIG starts again. The installation has to end all the same.
carry_on() {
  trap '' HUP PIPE
  if [ -t 1 ]; then
    exec > >(while IFS= read -r line || [ -n "$line" ]; do printf '%s\n' "$line" 2>/dev/null || true; done)
    RELAY=$!
  fi
}

finish() {
  rm -rf "$TMP"
  if [ -n "${RELAY:-}" ]; then
    exec >&- # the last lines come before the prompt
    wait "$RELAY" 2>/dev/null || true
  fi
  if [ "$1" != 0 ]; then
    # Only an update is shown on the web page.
    if [ "$ACTION" = sdrplay ]; then state "done"; else state failed; fi
  fi
}

main "$@"

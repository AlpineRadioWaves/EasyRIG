#!/usr/bin/env bash
# Installs, updates or removes EasyRIG on Raspberry Pi OS, Debian, Ubuntu and Linux Mint.
#
#   sudo bash install.sh                    install or update; settings and logbook stay
#   sudo bash install.sh --reset-password   new code for the first login
#   sudo bash install.sh --uninstall        remove the program, keep settings and logbook
#   sudo bash install.sh --uninstall --purge   remove everything, the logbook too
set -euo pipefail

# The folder this script lies in; empty when it comes through a pipe.
HERE=""
if [ -f "${BASH_SOURCE[0]:-}" ]; then HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); fi

REPO=AlpineRadioWaves/EasyRIG
BASE=/opt/easyrig
DATA=/var/lib/easyrig
CONF=/etc/easyrig.conf
UNIT=/etc/systemd/system/easyrig.service
RULES=/etc/udev/rules.d/60-easyrig.rules
HAMLIB=4.7.2
HAMLIB_SHA=ae1fcf2dbc80ea0786ea8f047b09399c3f7737d1930442f61a031708ed33e88f

# say "German" "English"
say() { case "${LANG:-}" in de*) printf '%s\n' "$1" ;; *) printf '%s\n' "$2" ;; esac; }
step() { printf '\n==> '; say "$@"; }
die() { printf '\n'; say "Abbruch: $1" "Stopped: $2" >&2; exit 1; }

# Keep long output away, but show its end when something goes wrong.
quiet() {
  "$@" >"$TMP/output" 2>&1 </dev/null && return
  tail -n 25 "$TMP/output"
  die "$1 ist fehlgeschlagen, siehe oben." "$1 failed, see above."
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
  step "Benötigte Pakete installieren" "Installing the required packages"
  export DEBIAN_FRONTEND=noninteractive
  quiet apt-get update
  quiet apt-get install -y --no-install-recommends python3 python3-aiohttp openssl ca-certificates curl \
    alsa-utils avahi-daemon avahi-utils iproute2
  /usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' ||
    die "Dieses System ist zu alt, EasyRIG braucht Python 3.9 oder neuer." "This system is too old, EasyRIG needs Python 3.9 or newer."
}

install_hamlib() {
  [ "$(cat $BASE/hamlib/.version 2>/dev/null || true)" = $HAMLIB ] && return
  step "Hamlib $HAMLIB für die Transceiver bauen. Auf einem Raspberry Pi dauert das einige Minuten." \
    "Building Hamlib $HAMLIB for the transceivers. This takes several minutes on a Raspberry Pi."
  quiet apt-get install -y --no-install-recommends gcc make libc6-dev libusb-1.0-0-dev pkg-config
  curl -fL --retry 3 -sS -o "$TMP/hamlib.tar.gz" \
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

install_app() {
  step "EasyRIG installieren" "Installing EasyRIG"
  local here=$HERE
  if [ -z "$here" ] || [ ! -f "$here/easyrig/__init__.py" ]; then
    # Started with curl or from the installed copy: fetch the current version.
    curl -fL --retry 3 -sS -o "$TMP/app.tar.gz" "https://github.com/$REPO/archive/refs/heads/main.tar.gz" ||
      die "EasyRIG ließ sich nicht von GitHub laden." "EasyRIG could not be downloaded from GitHub."
    mkdir "$TMP/app"
    tar -xzf "$TMP/app.tar.gz" -C "$TMP/app" --strip-components=1
    here=$TMP/app
  fi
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
  usermod -aG dialout,audio easyrig
  install -d -o easyrig -g easyrig -m 700 $DATA

  # ModemManager takes USB serial adapters for modems and disturbs the CAT connection.
  mkdir -p "${RULES%/*}"
  cat >$RULES <<'EOF'
SUBSYSTEM=="tty", ATTRS{idVendor}=="10c4", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", ATTRS{idVendor}=="0403", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", ATTRS{idVendor}=="067b", ENV{ID_MM_DEVICE_IGNORE}="1"
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ENV{ID_MM_DEVICE_IGNORE}="1"
EOF
  udevadm control --reload 2>/dev/null || true
  udevadm trigger --subsystem-match=tty 2>/dev/null || true

  cat >$UNIT <<EOF
[Unit]
Description=EasyRIG remote station
Documentation=https://github.com/$REPO
Wants=network-online.target
After=network-online.target sound.target avahi-daemon.service

[Service]
EnvironmentFile=$CONF
WorkingDirectory=$BASE/app
ExecStart=/usr/bin/python3 -m easyrig --data $DATA --https-port \${HTTPS_PORT} --http-port \${HTTP_PORT}
User=easyrig
Group=easyrig
Restart=always
RestartSec=5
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
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK

[Install]
WantedBy=multi-user.target
EOF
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
  step "EasyRIG starten" "Starting EasyRIG"
  rm -rf $BASE/app.old
  if [ -d $BASE/app ]; then mv $BASE/app $BASE/app.old; fi
  mv $BASE/app.new $BASE/app
  systemctl daemon-reload
  systemctl enable -q easyrig
  systemctl restart easyrig
  if ! wait_ready; then
    journalctl -u easyrig -n 20 --no-pager || true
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
  printf '============================================================\n'
  if command -v ufw >/dev/null && [[ $(LC_ALL=C ufw status 2>/dev/null) == "Status: active"* ]]; then
    say "Die Firewall ist aktiv. Zugriff erlauben mit: sudo ufw allow $(port)/tcp" \
      "The firewall is active. To allow access: sudo ufw allow $(port)/tcp"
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
  systemctl disable --now easyrig 2>/dev/null || true
  rm -rf $BASE $UNIT $RULES
  systemctl daemon-reload
  if [ "$1" = yes ]; then
    rm -rf $DATA $CONF
    userdel easyrig 2>/dev/null || true
    say "EasyRIG wurde samt Einstellungen und Logbuch entfernt." "EasyRIG was removed, including settings and logbook."
  else
    say "EasyRIG wurde entfernt. Einstellungen und Logbuch liegen weiter in $DATA." \
      "EasyRIG was removed. Settings and logbook are still in $DATA."
  fi
}

main() {
  local action=install purge=no arg
  for arg in "$@"; do
    case "$arg" in
      --uninstall) action=uninstall ;;
      --purge) purge=yes ;;
      --reset-password) action=reset ;;
      *) die "Unbekannte Option: $arg" "Unknown option: $arg" ;;
    esac
  done
  if [ $purge = yes ] && [ $action != uninstall ]; then die "--purge gehört zu --uninstall." "--purge belongs to --uninstall."; fi
  check_system
  cd /
  case $action in
    uninstall) uninstall $purge; return ;;
    reset) reset_password; return ;;
  esac
  TMP=$(mktemp -d)
  trap 'rm -rf "$TMP"' EXIT
  install_packages
  mkdir -p $BASE
  install_hamlib
  install_app
  choose_ports
  start_app
  show_result
}

main "$@"

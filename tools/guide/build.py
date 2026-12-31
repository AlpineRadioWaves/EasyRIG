"""Builds the installation guide as PDF, in German and English: python3 tools/guide/build.py <folder with pictures> <target folder>

Needs playwright with Chromium. The pictures are de-login.png, de-guide.png, de-update.png, de-main.png and the same with en-.
The windows of other programs are drawn here on purpose: they only show what to choose there.
"""
import base64
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from easyrig import __version__  # noqa: E402

LINE = "curl -fsSL https://raw.githubusercontent.com/AlpineRadioWaves/EasyRIG/main/install.sh | sudo bash"
AGAIN = "sudo bash /opt/easyrig/install.sh"
pictures, target = Path(sys.argv[1]), Path(sys.argv[2])


def data(path, kind):
    return f"data:{kind};base64," + base64.b64encode(Path(path).read_bytes()).decode()


FONTS = ROOT / "easyrig/static/fonts"
STYLE = """
@font-face{font-family:B;src:url(%s);font-weight:400}@font-face{font-family:B;src:url(%s);font-weight:700}@font-face{font-family:M;src:url(%s)}
@page{size:A4;margin:17mm 17mm 18mm}
*{box-sizing:border-box}body{margin:0;font:10.6pt/1.5 B;color:#1c2126;-webkit-print-color-adjust:exact}
h1{font-size:21pt;line-height:1.2;margin:0 0 4mm;break-before:page;break-after:avoid;border-bottom:1.2mm solid #ffa62b;padding-bottom:2.5mm}
h1 b{color:#b56500;font-weight:700;margin-right:3mm}h2{font-size:13pt;margin:6mm 0 2mm;break-after:avoid}p{margin:0 0 3mm}ul,ol{margin:0 0 3mm;padding-left:6mm}li{margin:0 0 1.4mm}
a{color:#0b5aa8;text-decoration:none}code{font:9.6pt M;background:#eef1f4;padding:.2mm 1.2mm;border-radius:1mm;white-space:nowrap}
.cover{height:258mm;margin:-1mm;padding:18mm 14mm;background:#14181c;color:#e9edf0;border-radius:4mm;display:flex;flex-direction:column}
.cover .n{font-size:58pt;font-weight:700;line-height:1;letter-spacing:-.5mm}.cover .n i{font-style:normal;color:#ffb454}.cover .t{font-size:23pt;margin:7mm 0 2mm}.cover .s{color:#b9c2ca;font-size:12.5pt}
.cover img{width:100%%;border-radius:2.5mm;border:.4mm solid #4a525a;margin:12mm 0 0}.cover .v{margin-top:auto;color:#b9c2ca;font-size:10pt}
.sh{background:#14181c;color:#e6ebef;font:9pt/1.55 M;border-radius:2.2mm;padding:3.5mm 4.5mm;margin:0 0 3.5mm;white-space:pre-wrap;overflow-wrap:anywhere;break-inside:avoid}.sh.one{font-size:7.7pt;white-space:nowrap;padding-left:3.5mm}.sh i{font-style:normal;color:#ffb454}.sh u{text-decoration:none;color:#7fd69a}
.box{border-left:1.4mm solid #ffa62b;background:#fff5e6;padding:3mm 4mm;margin:0 0 4mm;border-radius:0 2mm 2mm 0;break-inside:avoid}.box.g{border-color:#2f9e58;background:#eaf7ef}.box.r{border-color:#d3342c;background:#fdeceb}.box p:last-child,.box ul:last-child{margin:0}
.two{display:grid;grid-template-columns:1fr 1fr;gap:4mm;margin:0 0 4mm}.two>div{border:.3mm solid #cfd6dc;border-radius:2mm;padding:3.5mm 4mm;break-inside:avoid}.two h2{margin:0 0 2mm;font-size:12pt}
.st{display:grid;grid-template-columns:9mm 1fr 82mm;gap:4mm;align-items:start;margin:0 0 2.6mm;break-inside:avoid}.st .k{width:9mm;height:9mm;border-radius:50%%;background:#ffa62b;font-weight:700;display:grid;place-items:center;font-size:12pt}.st.w{grid-template-columns:9mm 1fr}
.win{border:.3mm solid #aab3bb;border-radius:2mm;overflow:hidden;font-size:7.6pt;line-height:1.28;background:#fff}.win .h{background:#e4e8ec;padding:1.2mm 2.5mm;font-weight:700;display:flex;gap:1mm;align-items:center}.win .h s{width:2mm;height:2mm;border-radius:50%%;background:#aab3bb}
.win .b{display:grid;grid-template-columns:21mm 1fr}.win .l{background:#f2f4f6;padding:2mm;color:#5a646d}.win .l b{color:#1c2126;display:block;background:#ffd9a0;margin:0 -1mm;padding:.2mm 1mm;border-radius:1mm}.win .l span{display:block}.win .r{padding:2.2mm 2.5mm}
.o{border:.25mm solid #cfd6dc;border-radius:1mm;padding:.65mm 1.8mm;margin:0 0 .8mm;display:flex;justify-content:space-between;gap:2mm}.o.y{border:.5mm solid #e08600;background:#fff3df;font-weight:700}.o em{font-style:normal;color:#5a646d;font-weight:400}.go{display:inline-block;background:#1c2126;color:#fff;border-radius:1mm;padding:.6mm 3mm;float:right}
.fig{margin:0 0 4mm;break-inside:avoid}.fig img{width:100%%;border-radius:2mm;display:block}.cap{font-size:8.6pt;color:#56606a;margin:1.2mm 0 0}
table{border-collapse:collapse;width:100%%;margin:0 0 4mm;font-size:9.8pt}td,th{border-bottom:.25mm solid #cfd6dc;padding:1.9mm 2mm;text-align:left;vertical-align:top}th{background:#eef1f4}tr{break-inside:avoid}td code{white-space:normal;overflow-wrap:anywhere}
.toc{list-style:none;padding:0}.toc li{border-bottom:.25mm solid #dfe4e8;padding:1.6mm 0;margin:0}.toc b{color:#b56500;display:inline-block;width:8mm}
"""


def step(n, text, drawing=""):
    return f'<div class="st{"" if drawing else " w"}"><div class="k">{n}</div><div>{text}</div>{f"<div>{drawing}</div>" if drawing else ""}</div>'


def imager(names, at, inside):
    side = "".join(f"<b>{n}</b>" if n == at else f"<span>{n}</span>" for n in names)
    return f'<div class="win"><div class="h"><s></s><s></s><s></s> Raspberry Pi Imager</div><div class="b"><div class="l">{side}</div><div class="r">{inside}</div></div></div>'


def choice(*rows):
    return "".join(f'<div class="o{" y" if r.startswith("*") else ""}"><span>{r.lstrip("*").split("|")[0]}</span><em>{(r + "|").split("|")[1]}</em></div>' for r in rows)


def server(title, inside):
    return f'<div class="win"><div class="h"><s></s><s></s><s></s> {title}</div><div class="r">{inside}</div></div>'


def wiring(w):
    def box(x, y, wide, name, small, dark=False):
        a, b = ("#14181c", "#fff") if dark else ("#fff", "#1c2126")
        return (f'<rect x="{x}" y="{y}" width="{wide}" height="58" rx="8" fill="{a}" stroke="#7d8790" stroke-width="1.5"/><text x="{x + wide / 2}" y="{y + 26}" text-anchor="middle" font-weight="700" font-size="15" fill="{b}">{name}</text>'
                f'<text x="{x + wide / 2}" y="{y + 45}" text-anchor="middle" font-size="11.5" fill="{"#ffb454" if dark else "#56606a"}">{small}</text>')

    def link(d, x, y, text):
        return f'<path d="{d}" fill="none" stroke="#e08600" stroke-width="3"/><text x="{x}" y="{y}" text-anchor="middle" font-size="12" font-weight="700" fill="#b56500">{text}</text>'
    return (f'<svg viewBox="0 0 700 176" width="100%" role="img" aria-label="{w["alt"]}" style="font-family:B">'
            + link("M160 47H250", 205, 39, "USB") + link("M160 129H205V62H250", 183, 121, "USB") + link("M430 47H520", 475, 39, w["lan"]) + link("M605 76V112", 646, 98, w["wlan"])
            + box(10, 18, 150, "Transceiver", w["rig"]) + box(10, 100, 150, w["rot"], w["opt"]) + box(250, 18, 180, "Raspberry Pi / PC", w["pi"], True) + box(520, 18, 170, w["router"], w["net"]) + box(490, 112, 200, w["dev"], w["br"]) + "</svg>")


DE = {
    "lang": "de", "file": "EasyRIG-Installation-DE.pdf", "title": "Installationsanleitung", "sub": "Schritt für Schritt, auch ohne Linux-Kenntnisse", "state": "Stand: Version", "page": "Seite",
    "names": ["Gerät", "OS", "Speicher", "Anpassung", "Schreiben", "Fertig"],
    "wire": {"alt": "Transceiver und Rotor hängen per USB am Raspberry Pi, dieser am Router, bedient wird im Browser", "lan": "LAN-Kabel", "wlan": "LAN/WLAN", "rig": "CAT und Ton", "rot": "Rotor, Antenne", "opt": "falls vorhanden", "pi": "hier läuft EasyRIG", "router": "Router", "net": "Heimnetz", "dev": "PC, Tablet, Handy", "br": "nur ein Browser nötig"},
}
EN = {
    "lang": "en", "file": "EasyRIG-Installation-EN.pdf", "title": "Installation guide", "sub": "Step by step, no Linux knowledge needed", "state": "As of version", "page": "Page",
    "names": ["Device", "OS", "Storage", "Customisation", "Writing", "Done"],
    "wire": {"alt": "Transceiver and rotator are connected to the Raspberry Pi by USB, the Pi to the router, operation is in the browser", "lan": "LAN cable", "wlan": "LAN/Wi-Fi", "rig": "CAT and sound", "rot": "Rotator, antenna", "opt": "if you have them", "pi": "EasyRIG runs here", "router": "Router", "net": "home network", "dev": "PC, tablet, phone", "br": "only needs a browser"},
}


def german(L):
    n, shot = L["names"], lambda name: data(pictures / f"de-{name}.png", "image/png")
    return f"""
<h1 style="break-before:page">Inhalt</h1><ul class="toc"><li><b>1</b>Das Wichtigste vorab</li><li><b>2</b>Linux auf dem Raspberry Pi</li><li><b>3</b>Linux auf einem PC</li><li><b>4</b>Mit dem Computer verbinden (SSH)</li><li><b>5</b>EasyRIG installieren</li><li><b>6</b>Erste Anmeldung und Einrichtung</li><li><b>7</b>Updates</li><li><b>8</b>Nützliche Befehle</li><li><b>9</b>Wenn etwas nicht klappt</li></ul>
<h2>So hängt alles zusammen</h2><div class="fig">{wiring(L["wire"])}<p class="cap">EasyRIG läuft auf dem kleinen Computer neben dem Funkgerät. Bedient wird es von jedem Gerät im Heimnetz aus, dort muss nichts installiert werden.</p></div>
<div class="box"><p><b>Erst einmal nur ausprobieren?</b> Unter <a href="https://alpineradiowaves.github.io/EasyRIG/">alpineradiowaves.github.io/EasyRIG</a> läuft eine Demo im Browser, ganz ohne Installation.</p></div>

<h1><b>1</b>Das Wichtigste vorab</h1>
<p>EasyRIG braucht nur ein frisches Linux mit Internetzugang. <b>Alles andere bringt das Installationsscript selbst mit.</b></p>
<div class="two"><div><h2>✔ Das brauchst du</h2><ul><li>Raspberry Pi 4 oder 5, oder einen PC mit Linux</li><li>Für den Pi: Speicherkarte ab 32 GB (Empfehlung) und das passende Originalnetzteil, beim Pi 5 mit 27 Watt</li><li>Netzwerkkabel zum Router (WLAN geht auch, ein Kabel ist zuverlässiger)</li><li>USB-Kabel zum Transceiver</li><li>Einen zweiten Computer zum Vorbereiten</li></ul></div>
<div><h2>✘ Das brauchst du nicht</h2><ul><li><b>keine grafische Oberfläche</b> (GUI, Desktop)</li><li><b>keinen Webserver</b> wie Apache oder nginx, EasyRIG hat einen eingebaut</li><li>keine Datenbank, kein PHP, kein Docker</li><li>kein Hamlib und kein WSJT-X vorab installieren</li><li>am Pi weder Bildschirm noch Tastatur</li></ul></div></div>
<h2>Welches Linux?</h2><table><tr><th>Computer</th><th>Empfehlung</th></tr><tr><td>Raspberry Pi 4 oder 5</td><td><b>Raspberry Pi OS Lite (64-bit)</b>, „Lite“ heißt: ohne Desktop</td></tr><tr><td>PC oder Mini-PC</td><td><b>Ubuntu Server LTS</b> oder <b>Debian</b> ohne Desktop</td></tr><tr><td>Schon vorhanden</td><td>Debian ab 11, Ubuntu ab 22.04 oder Linux Mint ab 21. Ein Desktop stört nicht, er ist nur nicht nötig.</td></tr></table>
<div class="box"><p><b>Läuft auf dem Computer schon ein Webserver?</b> Dann ist Port 443 belegt, und EasyRIG nimmt automatisch 8443. Die Adresse lautet dann <code>https://easyrig.local:8443</code>.</p></div>
<div class="box"><p><b>Andere Funkprogramme</b> dürfen nicht gleichzeitig denselben USB-Anschluss des Transceivers verwenden. Am besten bekommt EasyRIG einen eigenen Computer.</p></div>

<h1><b>2</b>Linux auf dem Raspberry Pi</h1>
<p>Lade an deinem normalen Computer den <b>Raspberry Pi Imager</b> von <a href="https://www.raspberrypi.com/software/">raspberrypi.com/software</a> (Windows, macOS, Linux) und starte ihn. Bitte die neueste Version nehmen. Stecke die Speicherkarte ein. <b>Alles auf der Karte wird gelöscht.</b></p>
{step(1, "<b>Gerät:</b> dein Modell wählen, dann <b>Weiter</b>.", imager(n, n[0], choice("*Raspberry Pi 5", "Raspberry Pi 4") + '<span class="go">Weiter</span>'))}
{step(2, "<b>OS:</b> Nicht den ersten Eintrag nehmen, der hat einen Desktop. Öffne <b>Raspberry Pi OS (other)</b> und wähle <b>Raspberry Pi OS Lite (64-bit)</b>.", imager(n, n[1], choice("Raspberry Pi OS (64-bit)|mit Desktop", "Raspberry Pi OS (other)|öffnen", "*Raspberry Pi OS Lite (64-bit)|ohne Desktop")))}
{step(3, "<b>Speicher:</b> die Speicherkarte wählen. Genau hinsehen, damit es nicht die falsche Festplatte ist.", imager(n, n[2], choice("*SD-Karte|32 GB")))}
{step(4, "<b>Anpassung:</b> Hier alles eintragen, damit der Pi ohne Bildschirm startet:<ul><li><b>Hostname:</b> <code>easyrig</code></li><li><b>Lokalisierung:</b> Zeitzone und Tastatur</li><li><b>Benutzer:</b> Name und Passwort selbst wählen und <b>aufschreiben</b></li><li><b>WLAN:</b> nur ohne Netzwerkkabel nötig</li><li><b>Fernzugriff:</b> <b>SSH aktivieren</b>, mit Passwort</li></ul>", imager(n, n[3], choice("*Hostname|easyrig", "Lokalisierung|Wien, de", "*Benutzer|funker / ••••••••", "WLAN|bei Bedarf", "*SSH aktivieren|ein", "Raspberry Pi Connect|aus")))}
{step(5, "<b>Schreiben:</b> Zusammenfassung ansehen, bestätigen und warten, bis auch die Prüfung fertig ist.", imager(n, n[4], choice("Raspberry Pi 5", "Raspberry Pi OS Lite (64-bit)", "Anpassungen: Hostname, Benutzer, SSH") + '<span class="go">Schreiben</span>'))}
{step(6, "Karte in den Pi stecken, <b>Netzwerkkabel</b> anschließen, zuletzt das <b>Netzteil</b>. Der erste Start dauert ein paar Minuten. Weiter mit Kapitel 4.")}
<p class="cap">Die Fenster sind vereinfacht nachgezeichnet. Je nach Version und Sprache heißen die Punkte im Imager etwas anders, etwa „Customisation“ statt „Anpassung“.</p>

<h1><b>3</b>Linux auf einem PC</h1>
<div class="box r"><p><b>Achtung:</b> Die Installation löscht die ausgewählte Festplatte. Vorher alles sichern, was du noch brauchst.</p></div>
<ol><li><b>Ubuntu Server LTS</b> von <a href="https://ubuntu.com/download/server">ubuntu.com/download/server</a> laden.</li><li>Die Datei mit einem Programm wie <b>balenaEtcher</b> oder <b>Rufus</b> auf einen USB-Stick schreiben. Nur kopieren reicht nicht.</li><li>Den PC vom Stick starten. Das Bootmenü öffnet meist F12, F11, F10 oder ESC.</li><li>„Try or Install Ubuntu Server“ wählen und den Fragen folgen. Die meisten Vorgaben passen. Wichtig sind diese vier Seiten:</li></ol>
{step("A", "<b>Art der Installation:</b> „Ubuntu Server“. Eine Oberfläche ist hier gar nicht dabei, das ist richtig so.", server("Choose type of install", choice("*(X) Ubuntu Server", "( ) Ubuntu Server (minimized)")))}
{step("B", "<b>Profil:</b> Als Namen des Servers <code>easyrig</code> eintragen, dazu Benutzername und Passwort. Bitte aufschreiben.", server("Profile configuration", choice("*Your server's name|easyrig", "*Pick a username|funker", "Choose a password|••••••••")))}
{step("C", "<b>SSH:</b> <b>Install OpenSSH server</b> ankreuzen. Damit erreichst du den PC später vom Schreibtisch aus.", server("SSH configuration", choice("*[X] Install OpenSSH server")))}
{step("D", "<b>Zusätzliche Programme:</b> <b>nichts</b> auswählen, einfach weiter.", server("Featured server snaps", choice("[ ] docker", "[ ] nextcloud", "[ ] …")))}
<p>Nach dem Neustart den Stick abziehen. Weiter mit Kapitel 4.</p>
<div class="box"><p><b>Lieber Debian?</b> Bei der „Softwareauswahl“ nur <b>SSH-Server</b> und <b>Standard-Systemwerkzeuge</b> ankreuzen, Desktop und Webserver abwählen. Das Passwort für <b>root leer lassen</b>, sonst fehlt der Befehl <code>sudo</code>, den die Installation braucht.</p></div>

<h1><b>4</b>Mit dem Computer verbinden (SSH)</h1>
<p>SSH ist ein Textfenster, in dem du Befehle auf dem anderen Computer eingibst. Das Programm ist schon da: unter <b>Windows</b> „Terminal“ oder „PowerShell“ öffnen, am <b>Mac</b> und unter <b>Linux</b> „Terminal“. Statt <code>funker</code> nimmst du deinen Benutzernamen:</p>
<div class="sh"><i>ssh funker@easyrig.local</i>
Are you sure you want to continue connecting (yes/no)? <i>yes</i>
funker@easyrig.local's password: <u>← beim Tippen ist nichts zu sehen, das ist normal</u>

funker@easyrig:~ $</div>
<p>Die Frage mit <code>yes</code> kommt nur beim ersten Mal. Steht am Ende <code>funker@easyrig</code>, bist du verbunden.</p>
<div class="box"><p><b>„easyrig.local“ wird nicht gefunden?</b> Dem Computer nach dem ersten Start ein paar Minuten Zeit geben. Hilft das nicht, in der Geräteliste des Routers nach <b>easyrig</b> suchen und die Adresse verwenden, zum Beispiel <code>ssh funker@192.168.1.50</code>.</p></div>
<div class="box g"><p>Hat der Computer Bildschirm und Tastatur, brauchst du kein SSH. Melde dich direkt an und gib die Befehle dort ein.</p></div>

<h1><b>5</b>EasyRIG installieren</h1>
<p>Eine einzige Zeile genügt. Kopiere sie in das Terminal und drücke ENTER:</p>
<div class="sh one"><i>{LINE}</i></div>
<p>Wenn nach einem Passwort gefragt wird, ist es das vom Linux-Benutzer. Danach arbeitet das Script allein:</p>
<ul><li>Es lädt EasyRIG und alle nötigen Pakete, auch Hamlib und die Programme für die digitalen Betriebsarten.</li><li>Es richtet EasyRIG als Dienst ein. Nach einem Neustart oder Stromausfall startet es von selbst.</li><li>Das <b>erste Mal dauert länger</b>, weil einige Programme am Gerät gebaut werden. Das Fenster bitte offen lassen und den Computer nicht ausschalten.</li></ul>
<p>Am Ende steht die Adresse und ein <b>sechsstelliger Code</b>:</p>
<div class="sh">==> EasyRIG starten

============================================================
 EasyRIG läuft. Im Browser öffnen:

   <u>https://easyrig.local</u>
   <u>https://192.168.1.50</u>

 Code für die erste Anmeldung: <i>482913</i>

 Beim ersten Aufruf warnt der Browser, weil das Zertifikat von
 EasyRIG selbst stammt. In den Einstellungen gibt es die Datei,
 mit der die Warnung verschwindet.
============================================================</div>
<p class="cap">Beispiel. Bei dir stehen eine andere Adresse und ein anderer Code. Ist Linux auf Englisch eingestellt, sind auch die Meldungen englisch.</p>
<div class="box"><p><b>Abgebrochen?</b> Die Meldung am Ende nennt den Grund. Meistens fehlt nur kurz das Internet: Dieselbe Zeile einfach noch einmal eingeben, das schadet nicht.</p></div>
<h2>Nur bei einem SDRplay-Empfänger</h2><p>Der Hersteller verlangt, dass du seine Lizenz bestätigst. Deshalb gibt es dafür einen eigenen Befehl, nach der Installation:</p><div class="sh"><i>{AGAIN} --sdrplay</i></div>

<h1><b>6</b>Erste Anmeldung und Einrichtung</h1>
<div class="st" style="grid-template-columns:1fr 78mm"><div><ol><li>Transceiver und andere Geräte per USB anschließen und einschalten.</li><li>Am PC, Tablet oder Handy <b>https://easyrig.local</b> öffnen.</li><li>Der Browser warnt, weil EasyRIG sein Zertifikat selbst ausstellt. Auf <b>Erweitert</b> und dann <b>Weiter</b> gehen. In deinem Heimnetz ist das in Ordnung.</li><li>Das <b>Rufzeichen des Stationsbesitzers</b> oder Stationsverantwortlichen eintragen. Wer hier steht, wird Administrator.</li><li>Den <b>Code</b> aus dem Terminal eingeben und ein <b>Passwort</b> mit mindestens 10 Zeichen festlegen.</li></ol><div class="box"><p>Das Passwort für EasyRIG und das vom Linux-Benutzer sind zwei verschiedene.</p></div></div><div class="fig"><img src="{shot("login")}" alt="Erste Anmeldung"></div></div>
<h2>Der Assistent</h2><p>Danach führt ein Assistent durch Standort, Transceiver, Rotor, Antenne und Ton. Jeden Schritt kannst du überspringen und später unter EINSTELLUNGEN nachholen. <b>Anschluss suchen</b> findet den Transceiver selbst.</p>
<div class="fig"><img src="{shot("guide")}" alt="Assistent" style="width:52%;margin:auto"></div>
<div class="box g"><p><b>Senden ist zuerst gesperrt.</b> Du erlaubst es unter EINSTELLUNGEN &gt; Transceiver &gt; Senden und Schutz. Bitte mit Dummyload und kleiner Leistung beginnen.</p></div>

<h1><b>7</b>Updates</h1>
<h2>Im Browser, der einfache Weg</h2><ol><li>Als Administrator anmelden. Gibt es etwas Neues, meldet sich EasyRIG nach der Anmeldung.</li><li>Oder selbst nachsehen: <b>EINSTELLUNGEN &gt; SYSTEM &gt; Nach Updates suchen</b>.</li><li><b>Update installieren</b> drücken und warten. Der Balken zeigt, wie weit es ist. Danach die Seite neu laden.</li></ol><p>Auf derselben Seite lassen sich auch die Updates des <b>Betriebssystems</b> installieren.</p><div class="fig"><img src="{shot("update")}" alt="Update im Browser"><p class="cap">Beispiel mit einer erfundenen Version</p></div>
<h2>Im Terminal</h2><p>Das geht auch, wenn die Webseite einmal nicht erreichbar ist:</p><div class="sh"><i>{AGAIN}</i></div>
<div class="box g"><p><b>Einstellungen und Logbuch bleiben erhalten.</b> Ein Update dauert viel kürzer als die erste Installation, weil Hamlib und die anderen Programme schon da sind.</p></div>
<div class="box"><p>Während eines Updates startet EasyRIG kurz neu. Also nicht mitten in einem QSO, und den Computer nicht ausschalten.</p></div>
<h2>Sicherung</h2><p>EasyRIG sichert sich täglich selbst auf dem Gerät. Zusätzlich empfehlenswert: ein USB-Stick, einzurichten unter EINSTELLUNGEN &gt; SYSTEM. Dort kannst du auch alle Einstellungen in eine Datei exportieren, zum Beispiel vor einem Umzug auf einen neuen Computer. Logbücher sind in dieser Datei nicht enthalten, sie lassen sich im LOGBUCH als ADIF exportieren.</p>

<h1><b>8</b>Nützliche Befehle</h1>
<table><tr><th style="width:52mm">Zweck</th><th>Befehl im Terminal</th></tr>
<tr><td>Update oder Reparatur</td><td><code>{AGAIN}</code></td></tr><tr><td>Passwort des Administrators vergessen</td><td><code>{AGAIN} --reset-password</code><br>zeigt einen neuen Code</td></tr><tr><td>Neu starten</td><td><code>sudo systemctl restart easyrig</code></td></tr><tr><td>Läuft EasyRIG?</td><td><code>systemctl status easyrig</code></td></tr><tr><td>Meldungen ansehen</td><td><code>journalctl -u easyrig -n 50</code></td></tr><tr><td>Treiber für SDRplay</td><td><code>{AGAIN} --sdrplay</code></td></tr><tr><td>Entfernen, Logbuch behalten</td><td><code>{AGAIN} --uninstall</code></td></tr><tr><td>Restlos entfernen, <b>auch das Logbuch</b></td><td><code>{AGAIN} --uninstall --purge</code></td></tr><tr><td>Computer herunterfahren</td><td><code>sudo poweroff</code></td></tr></table>
<p>Neustart, Herunterfahren und ein Terminal gibt es auch im Browser unter EINSTELLUNGEN &gt; SYSTEM.</p>
<h1><b>9</b>Wenn etwas nicht klappt</h1>
<table><tr><th style="width:62mm">Problem</th><th>Lösung</th></tr>
<tr><td>Die Seite easyrig.local öffnet nicht</td><td>Die Adresse mit Zahlen verwenden, die am Ende der Installation steht. Unbedingt <b>https://</b> davor schreiben.</td></tr><tr><td>Seite öffnet trotzdem nicht</td><td>Ist eine Firewall aktiv? Dann <code>sudo ufw allow 443/tcp</code> eingeben, bei Port 8443 entsprechend.</td></tr><tr><td>„sudo: command not found“</td><td>Debian wurde mit root-Passwort installiert. Mit <code>su -</code> anmelden und <code>apt install sudo</code> eingeben, danach <code>adduser funker sudo</code>. Neu anmelden.</td></tr><tr><td>„curl: command not found“</td><td><code>sudo apt update && sudo apt install -y curl</code></td></tr><tr><td>Der Code ist nicht mehr zu sehen</td><td>Dieselbe Installationszeile noch einmal eingeben, er wird wieder angezeigt.</td></tr><tr><td>Transceiver wird nicht gefunden</td><td>Ist er eingeschaltet und das USB-Kabel in Ordnung? Andere Programme beenden, die CAT benutzen. Sonst Anschluss und Baudrate von Hand wählen.</td></tr><tr><td>Zugriff von unterwegs</td><td>Ein VPN wie WireGuard oder Tailscale verwenden, keine Portweiterleitung. Danach EINSTELLUNGEN &gt; Remotebetrieb einschalten.</td></tr></table>
<p>Mehr zu Rotor, Antennen, Winlink und den Einstellungen am Transceiver steht in der <a href="https://github.com/AlpineRadioWaves/EasyRIG/blob/main/INSTALL.md#deutsch">ausführlichen Anleitung auf GitHub</a>. Fehler bitte dort unter <a href="https://github.com/AlpineRadioWaves/EasyRIG/issues">Issues</a> melden. 73!</p>"""


def english(L):
    n, shot = L["names"], lambda name: data(pictures / f"en-{name}.png", "image/png")
    return f"""
<h1 style="break-before:page">Contents</h1><ul class="toc"><li><b>1</b>The essentials first</li><li><b>2</b>Linux on the Raspberry Pi</li><li><b>3</b>Linux on a PC</li><li><b>4</b>Connecting to the computer (SSH)</li><li><b>5</b>Installing EasyRIG</li><li><b>6</b>First login and setup</li><li><b>7</b>Updates</li><li><b>8</b>Useful commands</li><li><b>9</b>If something does not work</li></ul>
<h2>How it all fits together</h2><div class="fig">{wiring(L["wire"])}<p class="cap">EasyRIG runs on the small computer next to the radio. You operate it from any device in your home network, where nothing has to be installed.</p></div>
<div class="box"><p><b>Just want to try it first?</b> There is a demo for the browser at <a href="https://alpineradiowaves.github.io/EasyRIG/">alpineradiowaves.github.io/EasyRIG</a>, without any installation.</p></div>

<h1><b>1</b>The essentials first</h1>
<p>EasyRIG only needs a fresh Linux with internet access. <b>The installation script brings everything else.</b></p>
<div class="two"><div><h2>✔ What you need</h2><ul><li>Raspberry Pi 4 or 5, or a PC with Linux</li><li>For the Pi: memory card of 32 GB or more (recommended) and the proper original power supply, for the Pi 5 the one with 27 watts</li><li>Network cable to the router (Wi-Fi works, too, a cable is more reliable)</li><li>USB cable to the transceiver</li><li>A second computer for the preparation</li></ul></div>
<div><h2>✘ What you do not need</h2><ul><li><b>no graphical interface</b> (GUI, desktop)</li><li><b>no web server</b> such as Apache or nginx, EasyRIG has its own</li><li>no database, no PHP, no Docker</li><li>no Hamlib and no WSJT-X installed beforehand</li><li>neither screen nor keyboard at the Pi</li></ul></div></div>
<h2>Which Linux?</h2><table><tr><th>Computer</th><th>Recommendation</th></tr><tr><td>Raspberry Pi 4 or 5</td><td><b>Raspberry Pi OS Lite (64-bit)</b>, "Lite" means: without a desktop</td></tr><tr><td>PC or mini PC</td><td><b>Ubuntu Server LTS</b> or <b>Debian</b> without a desktop</td></tr><tr><td>Already there</td><td>Debian 11, Ubuntu 22.04 or Linux Mint 21, or newer. A desktop does no harm, it is just not needed.</td></tr></table>
<div class="box"><p><b>Is a web server already running on the computer?</b> Then port 443 is taken and EasyRIG uses 8443 by itself. The address is <code>https://easyrig.local:8443</code> in that case.</p></div>
<div class="box"><p><b>Other radio programs</b> must not use the same USB port of the transceiver at the same time. It is best to give EasyRIG a computer of its own.</p></div>

<h1><b>2</b>Linux on the Raspberry Pi</h1>
<p>On your normal computer, download the <b>Raspberry Pi Imager</b> from <a href="https://www.raspberrypi.com/software/">raspberrypi.com/software</a> (Windows, macOS, Linux) and start it. Please use the latest version. Insert the memory card. <b>Everything on the card will be erased.</b></p>
{step(1, "<b>Device:</b> choose your model, then <b>Next</b>.", imager(n, n[0], choice("*Raspberry Pi 5", "Raspberry Pi 4") + '<span class="go">Next</span>'))}
{step(2, "<b>OS:</b> do not take the first entry, it has a desktop. Open <b>Raspberry Pi OS (other)</b> and choose <b>Raspberry Pi OS Lite (64-bit)</b>.", imager(n, n[1], choice("Raspberry Pi OS (64-bit)|with desktop", "Raspberry Pi OS (other)|open", "*Raspberry Pi OS Lite (64-bit)|no desktop")))}
{step(3, "<b>Storage:</b> choose the memory card. Look carefully, so that it is not the wrong disk.", imager(n, n[2], choice("*SD card|32 GB")))}
{step(4, "<b>Customisation:</b> fill in everything here, so that the Pi starts without a screen:<ul><li><b>Hostname:</b> <code>easyrig</code></li><li><b>Localisation:</b> time zone and keyboard</li><li><b>User:</b> choose name and password and <b>write them down</b></li><li><b>Wi-Fi:</b> only needed without a network cable</li><li><b>Remote access:</b> <b>Enable SSH</b>, with password</li></ul>", imager(n, n[3], choice("*Hostname|easyrig", "Localisation|London, gb", "*User|operator / ••••••••", "Wi-Fi|if needed", "*Enable SSH|on", "Raspberry Pi Connect|off")))}
{step(5, "<b>Writing:</b> check the summary, confirm, and wait until the verification is finished, too.", imager(n, n[4], choice("Raspberry Pi 5", "Raspberry Pi OS Lite (64-bit)", "Customisation: hostname, user, SSH") + '<span class="go">Write</span>'))}
{step(6, "Put the card into the Pi, connect the <b>network cable</b> and the <b>power supply</b> last. The first start takes a few minutes. Continue with chapter 4.")}
<p class="cap">The windows are simplified drawings. The wording in the Imager can differ slightly from version to version.</p>

<h1><b>3</b>Linux on a PC</h1>
<div class="box r"><p><b>Attention:</b> the installation erases the chosen disk. Back up everything you still need first.</p></div>
<ol><li>Download <b>Ubuntu Server LTS</b> from <a href="https://ubuntu.com/download/server">ubuntu.com/download/server</a>.</li><li>Write the file to a USB stick with a program such as <b>balenaEtcher</b> or <b>Rufus</b>. Copying it is not enough.</li><li>Start the PC from the stick. The boot menu usually opens with F12, F11, F10 or ESC.</li><li>Choose "Try or Install Ubuntu Server" and follow the questions. Most defaults are fine. These four pages matter:</li></ol>
{step("A", "<b>Type of installation:</b> “Ubuntu Server”. It has no graphical interface at all, and that is right.", server("Choose type of install", choice("*(X) Ubuntu Server", "( ) Ubuntu Server (minimized)")))}
{step("B", "<b>Profile:</b> enter <code>easyrig</code> as the name of the server, and a user name and password. Please write them down.", server("Profile configuration", choice("*Your server's name|easyrig", "*Pick a username|operator", "Choose a password|••••••••")))}
{step("C", "<b>SSH:</b> tick <b>Install OpenSSH server</b>. It lets you reach the PC from your desk later.", server("SSH configuration", choice("*[X] Install OpenSSH server")))}
{step("D", "<b>Additional programs:</b> choose <b>nothing</b>, just continue.", server("Featured server snaps", choice("[ ] docker", "[ ] nextcloud", "[ ] …")))}
<p>Remove the stick after the restart. Continue with chapter 4.</p>
<div class="box"><p><b>Prefer Debian?</b> At "Software selection" only tick <b>SSH server</b> and <b>standard system utilities</b>, untick desktop and web server. Leave the <b>root password empty</b>, otherwise the command <code>sudo</code> is missing, which the installation needs.</p></div>

<h1><b>4</b>Connecting to the computer (SSH)</h1>
<p>SSH is a text window in which you type commands on the other computer. The program is already there: open "Terminal" or "PowerShell" on <b>Windows</b>, "Terminal" on a <b>Mac</b> or <b>Linux</b>. Use your own user name instead of <code>operator</code>:</p>
<div class="sh"><i>ssh operator@easyrig.local</i>
Are you sure you want to continue connecting (yes/no)? <i>yes</i>
operator@easyrig.local's password: <u>← nothing is shown while you type, that is normal</u>

operator@easyrig:~ $</div>
<p>The question with <code>yes</code> only comes the first time. If you see <code>operator@easyrig</code> at the end, you are connected.</p>
<div class="box"><p><b>"easyrig.local" is not found?</b> Give the computer a few minutes after the first start. If that does not help, look for <b>easyrig</b> in the device list of your router and use its address, for example <code>ssh operator@192.168.1.50</code>.</p></div>
<div class="box g"><p>If the computer has a screen and a keyboard you do not need SSH. Log in there and type the commands directly.</p></div>

<h1><b>5</b>Installing EasyRIG</h1>
<p>A single line is enough. Copy it into the terminal and press ENTER:</p>
<div class="sh one"><i>{LINE}</i></div>
<p>If it asks for a password, it means the one of your Linux user. The script does the rest by itself:</p>
<ul><li>It downloads EasyRIG and all packages it needs, including Hamlib and the programs for the digital modes.</li><li>It sets up EasyRIG as a service, which starts by itself after a restart or a power failure.</li><li>The <b>first time takes longer</b>, because some programs are built on the device. Please leave the window open and do not switch off the computer.</li></ul>
<p>At the end you see the address and a <b>six-digit code</b>:</p>
<div class="sh">==> Starting EasyRIG

============================================================
 EasyRIG is running. Open in the browser:

   <u>https://easyrig.local</u>
   <u>https://192.168.1.50</u>

 Code for the first login: <i>482913</i>

 The browser warns on the first visit because EasyRIG issued the
 certificate itself. The settings page offers the file that
 makes the warning go away.
============================================================</div>
<p class="cap">Example. Your address and your code are different.</p>
<div class="box"><p><b>Stopped?</b> The message at the end tells the reason. Usually the internet was gone for a moment: just enter the same line again, this does no harm.</p></div>
<h2>Only for an SDRplay receiver</h2><p>Its maker wants you to accept a licence. That is why there is a separate command, after the installation:</p><div class="sh"><i>{AGAIN} --sdrplay</i></div>

<h1><b>6</b>First login and setup</h1>
<div class="st" style="grid-template-columns:1fr 78mm"><div><ol><li>Connect the transceiver and other devices by USB and switch them on.</li><li>Open <b>https://easyrig.local</b> on your PC, tablet or phone.</li><li>The browser warns, because EasyRIG issues its own certificate. Choose <b>Advanced</b> and then <b>Proceed</b>. In your home network that is fine.</li><li>Enter the <b>callsign of the station owner</b> or of whoever is responsible for the station. This person becomes the administrator.</li><li>Enter the <b>code</b> from the terminal and choose a <b>password</b> of at least 10 characters.</li></ol><div class="box"><p>The password for EasyRIG and that of the Linux user are two different ones.</p></div></div><div class="fig"><img src="{shot("login")}" alt="First login"></div></div>
<h2>The assistant</h2><p>An assistant then guides you through location, transceiver, rotator, antenna and sound. You can skip every step and do it later in the SETTINGS. <b>Find port</b> finds the transceiver by itself.</p>
<div class="fig"><img src="{shot("guide")}" alt="Assistant" style="width:52%;margin:auto"></div>
<div class="box g"><p><b>Transmitting is locked at first.</b> You allow it under SETTINGS &gt; Transceiver &gt; Transmit and safety. Please begin with a dummy load and low power.</p></div>

<h1><b>7</b>Updates</h1>
<h2>In the browser, the easy way</h2><ol><li>Log in as administrator. If there is something new, EasyRIG tells you after the login.</li><li>Or look yourself: <b>SETTINGS &gt; SYSTEM &gt; Check for updates</b>.</li><li>Press <b>Install update</b> and wait. The bar shows how far it is. Then reload the page.</li></ol><p>The updates of the <b>operating system</b> can be installed on the same page.</p><div class="fig"><img src="{shot("update")}" alt="Update in the browser"><p class="cap">Example with an invented version</p></div>
<h2>In the terminal</h2><p>This also works if the web page cannot be reached:</p><div class="sh"><i>{AGAIN}</i></div>
<div class="box g"><p><b>Settings and logbook stay.</b> An update is much faster than the first installation, because Hamlib and the other programs are already there.</p></div>
<div class="box"><p>EasyRIG restarts briefly during an update. So not in the middle of a contact, and do not switch off the computer.</p></div>
<h2>Backup</h2><p>EasyRIG makes a backup on the device every day. We also recommend a USB stick, set up under SETTINGS &gt; SYSTEM. There you can export all settings to a file as well, for example before moving to a new computer. Logbooks are not in that file, they can be exported as ADIF in the LOGBOOK.</p>

<h1><b>8</b>Useful commands</h1>
<table><tr><th style="width:52mm">Purpose</th><th>Command in the terminal</th></tr>
<tr><td>Update or repair</td><td><code>{AGAIN}</code></td></tr><tr><td>Forgotten administrator password</td><td><code>{AGAIN} --reset-password</code><br>shows a new code</td></tr><tr><td>Restart</td><td><code>sudo systemctl restart easyrig</code></td></tr><tr><td>Is EasyRIG running?</td><td><code>systemctl status easyrig</code></td></tr><tr><td>Show messages</td><td><code>journalctl -u easyrig -n 50</code></td></tr><tr><td>Driver for SDRplay</td><td><code>{AGAIN} --sdrplay</code></td></tr><tr><td>Remove, keep the logbook</td><td><code>{AGAIN} --uninstall</code></td></tr><tr><td>Remove everything, <b>the logbook too</b></td><td><code>{AGAIN} --uninstall --purge</code></td></tr><tr><td>Shut down the computer</td><td><code>sudo poweroff</code></td></tr></table>
<p>Restart, shutdown and a terminal are also found in the browser under SETTINGS &gt; SYSTEM.</p>
<h1><b>9</b>If something does not work</h1>
<table><tr><th style="width:62mm">Problem</th><th>Solution</th></tr>
<tr><td>The page easyrig.local does not open</td><td>Use the address with numbers shown at the end of the installation. Be sure to type <b>https://</b> in front.</td></tr><tr><td>The page still does not open</td><td>Is a firewall active? Then enter <code>sudo ufw allow 443/tcp</code>, or the same with 8443.</td></tr><tr><td>"sudo: command not found"</td><td>Debian was installed with a root password. Log in with <code>su -</code>, enter <code>apt install sudo</code> and then <code>adduser operator sudo</code>. Log in again.</td></tr><tr><td>"curl: command not found"</td><td><code>sudo apt update && sudo apt install -y curl</code></td></tr><tr><td>The code is no longer visible</td><td>Enter the same installation line again, it will be shown once more.</td></tr><tr><td>The transceiver is not found</td><td>Is it switched on and the USB cable in order? Close other programs that use CAT. Otherwise choose port and baud rate by hand.</td></tr><tr><td>Access from outside</td><td>Use a VPN such as WireGuard or Tailscale, no port forwarding. Then switch on SETTINGS &gt; Remote operation.</td></tr></table>
<p>More about rotators, antennas, Winlink and the settings of the transceiver is in the <a href="https://github.com/AlpineRadioWaves/EasyRIG/blob/main/INSTALL.md">detailed guide on GitHub</a>. Please report errors there under <a href="https://github.com/AlpineRadioWaves/EasyRIG/issues">Issues</a>. 73!</p>"""


def build(browser, L, body):
    cover = (f'<div class="cover"><div class="n">Easy<i>RIG</i></div><div class="t">{L["title"]}</div><div class="s">{L["sub"]}<br>Raspberry Pi, Debian, Ubuntu, Linux Mint</div><img src="{data(pictures / (L["lang"] + "-main.png"), "image/png")}" alt="EasyRIG">'
             f'<div class="v">AlpineRadioWaves, OE4JHW<br>{L["state"]} {__version__}<br>github.com/AlpineRadioWaves/EasyRIG</div></div>')
    style = STYLE % tuple(data(FONTS / f, "font/woff2") for f in ("b612-latin-400-normal.woff2", "b612-latin-700-normal.woff2", "b612-mono-latin-400-normal.woff2"))
    page = browser.new_page()
    page.set_content(f'<!DOCTYPE html><html lang="{L["lang"]}"><head><meta charset="utf-8"><title>EasyRIG {L["title"]}</title><style>{style}</style></head><body>{cover}{body}</body></html>', wait_until="load")
    page.evaluate("document.fonts.ready")
    page.pdf(path=str(target / L["file"]), prefer_css_page_size=True, print_background=True, tagged=True, outline=True, display_header_footer=True, header_template="<span></span>",
             footer_template=f'<div style="font:7pt sans-serif;color:#6b757e;width:100%;padding:0 17mm;display:flex;justify-content:space-between"><span>EasyRIG {__version__}, {L["title"]}</span><span>{L["page"]} <span class="pageNumber"></span> / <span class="totalPages"></span></span></div>')
    page.close()


target.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    chromium = p.chromium.launch()
    build(chromium, DE, german(DE))
    build(chromium, EN, english(EN))
    chromium.close()

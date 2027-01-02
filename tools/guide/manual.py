"""Builds the user manual as PDF, in German and English: python3 tools/guide/manual.py <folder with pictures> <target folder>

Needs playwright with Chromium. The pictures come from shots.py.
"""
import sys
from pathlib import Path

from page import build, data
from playwright.sync_api import sync_playwright

pictures, target = Path(sys.argv[1]), Path(sys.argv[2])
DE = {"lang": "de", "file": "EasyRIG-Bedienung-DE.pdf", "title": "Bedienungsanleitung", "sub": "Funken im Browser, Seite für Seite erklärt", "state": "Stand: Version", "page": "Seite"}
EN = {"lang": "en", "file": "EasyRIG-Manual-EN.pdf", "title": "User manual", "sub": "Operating in the browser, explained page by page", "state": "As of version", "page": "Page"}


def fig(lang, name, caption="", width=100):
    return f'<div class="fig" style="width:{width}%;margin-left:auto;margin-right:auto"><img src="{data(pictures / f"{lang}-{name}.jpg", "image/jpeg")}" alt="">{f"""<p class="cap">{caption}</p>""" if caption else ""}</div>'


def table(head, rows, first="42mm"):
    return f'<table><tr><th style="width:{first}">{head[0]}</th>' + "".join(f"<th>{h}</th>" for h in head[1:]) + "</tr>" + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows) + "</table>"


def points(*items, kind="ul"):
    return f"<{kind}>" + "".join(f"<li>{i}</li>" for i in items) + f"</{kind}>"


def chapters(title, parts):
    """The list of contents and the numbered chapters."""
    return (f'<h1 style="break-before:page">{title}</h1><ul class="toc">' + "".join(f'<li><a href="#c{i}" style="color:inherit"><b>{i}</b>{name}</a></li>' for i, (name, _) in enumerate(parts, 1)) + "</ul>"
            + "".join(f'<h1 id="c{i}" style="padding-top:1mm"><b>{i}</b>{name}</h1>{body}' for i, (name, body) in enumerate(parts, 1)))


def german():
    pic = lambda name, caption="", width=100: fig("de", name, caption, width)
    return chapters("Inhalt", [
        ("Überblick", f"""
<p>EasyRIG läuft auf einem kleinen Computer neben dem Funkgerät. Bedient wird alles im Browser, am PC, Tablet oder Handy. Das Funkgerät bleibt gleichzeitig vor Ort bedienbar: Wer am Knopf dreht, sieht es auch im Browser.</p>
{pic("overview", "Die Seite PHONIE. Die Bilder in dieser Anleitung stammen aus der Simulation, Signale und Rufzeichen sind erfunden.")}
{table(("Nr.", "Was es ist"), (
    ("<b>1</b>", "<b>Tabs:</b> links vom Strich die Betriebsarten, rechts die Seiten für Spots, Wetter, Logbuch und Awards. Ein Rechtsklick auf DX-CLUSTER, XOTA, FUNKWETTER, LOGBUCH, AWARDS oder WEBCAM öffnet die Seite in einem eigenen Fenster, zum Beispiel für einen zweiten Bildschirm."),
    ("<b>2</b>", "<b>Kopfzeile:</b> Transceiver ein- und ausschalten, Zustand, dein Rufzeichen und wer sonst noch an der Station ist, Ton im Browser, heller oder dunkler Hintergrund, Sprache, Abmelden"),
    ("<b>3</b>", "<b>Einstellungen</b>"),
    ("<b>4</b>", "<b>Frequenz</b> von VFO A und VFO B, daneben das S-Meter. Beim Senden zeigt es Leistung, SWR und ALC."),
    ("<b>5, 6</b>", "<b>Band, Betriebsart, VFO und Split</b>"),
    ("<b>7</b>", "<b>Computer Audio:</b> was im Browser geschieht, also Lautstärke, Mikrofon, Kompressor und Equalizer"),
    ("<b>8</b>", "<b>Transceiver:</b> die Regler des Funkgeräts. Es erscheint nur, was dein Gerät auch kann."),
    ("<b>9</b>", "<b>Filter, Shift und Notch</b>"),
    ("<b>10</b>", "<b>Spektrum und Wasserfall</b>"),
    ("<b>11</b>", "<b>QSO loggen</b>"),
    ("<b>12</b>", "<b>Wetter, Sonnenaufgang, Uhrzeit:</b> Ein Klick auf das Wetter öffnet Vorhersage und Regenradar, einer auf die Uhr die Karte der Zeitzonen."),
    ("<b>13</b>", "<b>Rotor und Antenne</b>, wenn eingerichtet"),
    ("<b>14</b>", "<b>PTT</b>, die Sendetaste")), "16mm")}"""),
        ("Anmelden und abmelden", f"""
{points("Im Browser die Adresse der Station öffnen, zu Hause meist <b>https://easyrig.local</b>. Warnt der Browser vor dem Zertifikat, liegt das daran, dass EasyRIG es selbst ausstellt. In deinem Heimnetz ist das in Ordnung.",
        "Benutzername (meist dein Rufzeichen) und Passwort eingeben. <b>In diesem Browser nicht mehr fragen</b> bitte nur auf eigenen Geräten einschalten.",
        "Beim ersten Mal führt ein <b>Assistent</b> durch Standort, Transceiver, Ton, Rotor und Antenne. Jeder Schritt lässt sich überspringen.")}
<h2>Wenn die Station belegt ist</h2>
<p>Die Anmeldeseite zeigt, wer die Station gerade verwendet. Je nach Einstellung dürfen ein Admin und ein Benutzer gleichzeitig angemeldet sein, oder immer nur einer. Im zweiten Fall erscheinen die Eingabefelder erst, wenn die Station frei ist. Bist du schon angemeldet, steht in der Kopfzeile, wer sonst noch da ist.</p>
<h2>Abmelden</h2>
{points("Das Zeichen mit der Tür rechts oben meldet dich ab. Admins können dabei auch den Computer herunterfahren. Auf Wunsch fährt vorher die Antenne ein, der Rotor dreht in die Parkposition und der Transceiver geht aus. Der Computer lässt sich danach nur vor Ort wieder einschalten.",
        "Schließt du nur die Seite, ist die Station nach 2 Minuten wieder frei.",
        "Ist <b>Bei Inaktivität abmelden</b> eingeschaltet, fragt EasyRIG eine Minute vorher „Bist du noch da?“. Ein Klick genügt, und du bleibst angemeldet.",
        "Gibt es eine <b>maximale Nutzungsdauer</b>, steht die Restzeit in der Kopfzeile. Sie gilt nur für Benutzer, die von außen kommen, nicht für Admins.")}
<div class="box"><p><b>Passwort vergessen?</b> Ist der E-Mail-Versand eingerichtet, schickt EasyRIG einen Code. Sonst hilft ein Admin, oder am Computer der Station der Befehl <code>sudo bash /opt/easyrig/install.sh --reset-password</code>.</p></div>
<h2>Transceiver einschalten</h2>
<p>Der Schalter in der Kopfzeile schaltet das Funkgerät ein und aus, wenn es das über CAT beherrscht. Vor dem Ausschalten fragt EasyRIG nach. Achte darauf, ob noch jemand an der Station ist.</p>"""),
        ("Transceiver bedienen", f"""
{pic("rig", "", 54)}
{table(("Was du willst", "So geht es"), (
    ("Frequenz ändern", "Mit dem <b>Mausrad</b> über der Ziffer drehen, die sich ändern soll, oder die Ziffer oben oder unten antippen. Zum Eintippen auf <b>kHz</b> klicken, die Frequenz in kHz eingeben und ENTER drücken."),
    ("Band wechseln", "Auf das Band klicken. In den digitalen Betriebsarten stellt EasyRIG gleich die übliche Frequenz ein."),
    ("Betriebsart", "Auf die Taste klicken. <b>Rechtsklick</b> oder langes Drücken zeigt weitere Arten, zum Beispiel CW-L oder DATA-FM."),
    ("VFO wechseln", "<b>VFO A</b> oder <b>VFO B</b>. <b>A=B</b> gleicht beide an. Bei <b>SPLIT</b> zeigen RX und TX, welcher VFO empfängt und welcher sendet."),
    ("Filter, Shift, Notch", "Mit dem Mausrad über dem Feld oder direkt im Bild ziehen: die Flanken für die Breite, die Fläche für den Shift, die Kerbe für den Notch. Der runde Pfeil stellt den üblichen Wert wieder her. <b>DNF</b> ist das automatische Notchfilter."),
    ("Drehregler", "Mit dem Mausrad oder durch Ziehen. Die kleinen Schalter daneben schalten eine Funktion ein (grün) oder aus (rot)."),
    ("Platz schaffen", "<b>Einklappen</b> macht aus dem großen Feld eine Zeile. Jede Seite merkt sich das."))) }
<p>Dreht das Mausrad verkehrt herum, hilft der Schalter unter <b>Einstellungen &gt; Mein Account &gt; Mausrad</b>.</p>
<h2>Spektrum und Wasserfall</h2>
{points("<b>Klick</b> in das Bild stellt den Transceiver dorthin, das <b>Mausrad</b> verstellt in kleinen Schritten.",
        "Die Liste links unten bestimmt die Breite. <b>Mitte</b> hält deine Frequenz in der Mitte, bei <b>Fest</b> bleibt der Ausschnitt stehen. <b>2D</b> und <b>3D</b> ändern die Darstellung.",
        "<b>DX-Cluster</b> und <b>xOTA</b> blenden Rufzeichen ein. Ein Klick auf eines stellt die Frequenz ein und öffnet die passende Betriebsart.",
        "<b>Helligkeit</b> und <b>Kontrast</b> stehen auf Auto. Mit Ziehen oder dem Mausrad stellst du sie selbst ein.",
        "Der Schalter <b>Spektrum / Audio</b> zeigt stattdessen den Wasserfall des Tons.")}"""),
        ("Sprechen", f"""
<div class="box r"><p><b>Senden ist anfangs gesperrt.</b> Ein Admin erlaubt es unter <b>Einstellungen &gt; Senden und Schutz</b>. Beim ersten Mal bitte mit einer Dummyload und wenig Leistung beginnen und beim Gerät bleiben.</p></div>
{points("Bei <b>Computer Audio</b> den Schalter <b>Mic</b> einschalten und dem Browser das Mikrofon erlauben.",
        "Sprechen und <b>Mic-Gain</b> so einstellen, dass die Anzeige daneben grün bleibt.",
        "<b>PTT</b> gedrückt halten, oder die <b>Pfeiltaste nach oben</b>. Loslassen heißt Empfang. Mit <b>einrasten</b> genügt ein Druck zum Senden und einer zum Aufhören.",
        "Leistung, SWR und ALC beobachten. Die ALC soll nur leicht ausschlagen. <b>ESC</b> beendet das Senden sofort.", kind="ol")}
<h2>Equalizer</h2>
<p>Das Zeichen <b>EQ</b> öffnet ihn. Mit <b>Probe aufnehmen</b> und <b>Anhören</b> stellst du deine Stimme ein, ohne zu senden. Die Punkte auf der Linie lassen sich ziehen. Einstellungen kannst du als Profil speichern, etwa eines für DX und eines zum Klönen.</p>
<h2>Was EasyRIG beim Senden überwacht</h2>
{table(("Schutz", "Wirkung"), (
    ("SWR zu hoch", "Das Senden hört auf und bleibt gesperrt, bis du die Meldung bestätigst."),
    ("Verbindung reißt ab", "Das Gerät geht nach etwa einer Sekunde auf Empfang."),
    ("Zu lange gesendet", "Nach der eingestellten Zeit ist Schluss. Die Restzeit steht auf der PTT-Taste."),
    ("Falsches Band", "Gesendet wird nur auf Bändern, die ein Admin freigegeben hat, und innerhalb der Bandgrenzen. Nahe an der Grenze warnt EasyRIG.")))}
<div class="box"><p>Stelle zusätzlich am Funkgerät selbst die Sendezeitbegrenzung (TOT) ein. Sie wirkt auch, wenn der Computer ausfällt. Verantwortlich bleibt immer der Funkamateur an der Taste.</p></div>
{pic("safety", "Einstellungen, Senden und Schutz. Die Leistung lässt sich für jede Betriebsart eigens begrenzen.")}"""),
        ("QSOs loggen", f"""
{pic("log")}
{points("<b>Rufzeichen</b> eintippen. Name, Ort und Locator kommen aus deinem Log oder von QRZ.com und HamQTH, wenn du dort Zugänge eingetragen hast. Darüber stehen Land, Entfernung, Richtung und die Ortszeit der Gegenstation.",
        "Zeit, Band, Frequenz und Betriebsart füllt EasyRIG selbst aus. Rapport ergänzen und <b>Speichern</b>.",
        "<b>Short path</b> und <b>Long path</b> drehen den Rotor zur Gegenstation.",
        "<b>Spotten</b> meldet die Station an den DX-Cluster. Gesendet wird erst, wenn du im Fenster auf <b>Spot senden</b> klickst.",
        "Ein grüner Haken neben einem Rufzeichen heißt: schon im Log. Kräftig gilt für dieses Band und diese Betriebsart, blass für dieselbe Betriebsart auf einem anderen Band.")}
<h2>Textbefehle</h2>
<p>Das Feld <b>Rufzeichen</b> nimmt auch Befehle an. Sie zählen erst nach ENTER und werden nicht gespeichert:</p>
{table(("Eingabe", "Was passiert"), (("160, 80, 40 … 144, 432", "auf dieses Band wechseln"), ("14234.4 oder 7100", "auf diese Frequenz in kHz"), ("CW, SSB, USB, LSB, AM, FM", "Betriebsart wechseln"), ("MIC, NOMIC", "Mikrofon ein oder aus"), ("SYNCALL", "fehlende QSOs an alle eingerichteten Dienste senden, nach einer Rückfrage"), ("GETLOTW", "neue Bestätigungen von LoTW holen"), ("ABOUT, SET", "ABOUT oder die Einstellungen öffnen"), ("TEXT", "diese Liste zeigen"), ("EASYRIG", "Testmodus einschalten")), "56mm")}
<h2>Testmodus</h2>
<p>Gib <b>easyrig</b> als Rufzeichen ein und drücke ENTER. Jetzt kannst du alles gefahrlos ausprobieren: Empfang, Frequenz, Rotor und Antenne sind echt, aber es wird nichts gesendet, gespeichert oder hochgeladen. Ein gestreifter Balken erinnert daran. <b>Testmodus beenden</b> schaltet ihn aus.</p>
<h2>Ein Net leiten</h2>
{points("Auf der Seite PHONIE von <b>QSO</b> auf <b>NET</b> umschalten, einen Namen eingeben und <b>Net starten</b>.",
        "Das Rufzeichen jeder Station eintippen, die sich meldet, und ENTER drücken.",
        "<b>Fertig, nächste Station</b> geht weiter, <b>Später</b> stellt eine Station ans Ende. Das Zeichen mit der Tür meldet sie ab.",
        "<b>Nächste Runde</b> beginnt wieder mit allen. <b>Net beenden</b> schreibt jede Station einmal ins Log.", kind="ol")}"""),
        ("CW", f"""
{pic("cw", "", 84)}
<h2>Mitlesen</h2>
{points("Das Feld <b>Empfang</b> zeigt den Text des stärksten Signals, nach ein paar Sekunden auch sein Tempo. Ein Klick in den Wasserfall liest ein anderes Signal, <b>Stärkstes Signal</b> geht zurück.",
        "<b>Nachstimmen</b> stellt das Funkgerät genau auf das Signal ein, <b>Automatisch nachstimmen</b> macht das von selbst. Nach eigenem Senden ruht die Automatik, damit du nicht von der Frequenz wegläufst.",
        "Ein Klick auf ein Rufzeichen übernimmt es ins Log.")}
<h2>Geben</h2>
{points("Text eintippen und <b>Senden</b> klicken, oder eine der Tasten <b>F1</b> bis <b>F9</b> drücken. F1 ruft CQ, F9 antwortet der Station, die im Log-Fenster steht. <b>Texte bearbeiten</b> ändert sie.",
        "<b>Stopp (ESC)</b> hört sofort auf. Ein Rechtsklick in das Sendefenster leert es.",
        "Mit <b>Tasten ← →</b> gibst du von Hand, als Paddle (Iambic A oder B) oder als Handtaste. Den Mithörton hörst du sofort, das Funkgerät folgt etwas später.",
        "Bei eingeschaltetem <b>Üben</b> hörst du alles, aber es wird nicht gesendet.")}"""),
        ("DIGI-MODES: FT8, FT4, FT2", f"""
<p>Der Tab <b>DIGI-MODES</b> fasst FT8, FT4, FT2, JT9, JT65, FST4, Q65, JS8call, PSK, RTTY, WSPR und FST4W zusammen. Die Betriebsart wählst du in der Liste links unter dem Transceiver-Feld. Frequenz und DATA stellt EasyRIG ein, der Empfang beginnt von selbst. Der Tab öffnet beim nächsten Mal die zuletzt verwendete Betriebsart. Während des Sendens ist die Auswahl gesperrt.</p>
{pic("ft8")}
{points("An der Dummyload zwei- oder dreimal auf <b>Abstimmen</b> drücken. <b>Auto-Level</b> findet den Pegel, bei dem die ALC unter 5 % bleibt, und merkt ihn sich für jedes Band.",
        "<b>Doppelklick</b> auf eine Station startet das QSO. Der Ablauf geht von selbst weiter. Ein Klick in den Wasserfall setzt die Frequenz für Empfang und Senden, mit der Umschalttaste nur die zum Senden.",
        "<b>CQ rufen</b> ruft selbst. <b>Senden ein</b> schaltet das Senden ein und aus, <b>Senden stoppen</b> hört sofort auf.",
        "Ist das QSO fertig, fragt EasyRIG, ob es ins Log soll. Mit <b>QSOs automatisch speichern</b> geschieht das nach wenigen Sekunden von selbst.", kind="ol")}
<p>Links stehen alle Stationen, rechts nur die auf deiner Empfangsfrequenz und die, die dich rufen. Grün ist ein CQ-Ruf, <b>neu</b> heißt: Dieses Land fehlt dir noch.</p>
<div class="box"><p><b>Die Uhr muss stimmen</b>, auf etwa eine Sekunde genau. Der Computer der Station holt sich die Zeit normalerweise aus dem Internet.</p></div>
<h2>Vollautomatik</h2>
<p><b>CQ beantworten</b> antwortet selbstständig auf CQ-Rufe, <b>CQ rufen</b> ruft selbst. Beides endet nach sechs Minuten ohne Eingabe und wenn niemand mehr die Seite offen hat. Beachte, was in deinem Land für automatische Aussendungen gilt.</p>
<h2>Langsame Betriebsarten</h2>
<p><b>JT9, JT65, FST4 und Q65</b> bedienst du genauso, ein Durchgang dauert aber meist 60 Sekunden und ein QSO daher rund sechs Minuten. Bei FST4 und Q65 wählst du neben der Betriebsart die Länge eines Durchgangs, bei Q65 auch den Abstand der Töne von A (schmal, für Kurzwelle) bis E (breit, für die Mikrowellenbänder). Beide Stationen brauchen dieselbe Einstellung. Das Funkgerät sendet bis zu 110 Sekunden am Stück: Leistung verringern, und die längste Sendezeit in den Einstellungen darf nicht kürzer sein. Ohne Eingabe endet das Senden nach zehn Durchgängen, frühestens nach sechs Minuten.</p>
<h2>DXpeditionen</h2>
{points("<b>Hound</b> ruft einen Fox, <b>SuperHound</b> einen SuperFox. Zuerst die Frequenz einstellen, die die DXpedition bekannt gibt, dann auf den Fox doppelklicken.",
        "Mit <b>Fox</b> bist du selbst die DXpedition und arbeitest bis zu fünf Stationen gleichzeitig. Fertige QSOs kommen ohne Rückfrage ins Log. Auf den üblichen FT8-Frequenzen sendet ein Fox nicht.")}"""),
        ("DIGI-MODES: JS8call, PSK, RTTY", f"""
<h2>JS8call: getippte Nachrichten mit schwachen Signalen</h2>
{pic("js8", "", 88)}
{points("Station links anklicken, schreiben, ENTER. Daneben steht, wie lange die Sendung dauert. <b>ESC</b> stoppt sofort.",
        "<b>CQ rufen</b> ruft alle, <b>Wer hört mich?</b> sendet eine Bake. Mit <b>SNR?</b>, <b>GRID?</b> und den anderen Abfragen antwortet die Gegenstation von selbst.",
        "Empfangen werden immer alle fünf Geschwindigkeiten, die Tasten oben bestimmen nur, womit du sendest.",
        "<b>Automatisch antworten</b>, <b>Weiterleiten</b> und <b>Bake</b> sind anfangs aus. Sie arbeiten nur, solange du die Seite offen hast, und schalten sich nach einer Stunde ohne Eingabe ab.",
        "Der <b>Briefkasten</b> zeigt Nachrichten, die jemand für dich oder andere hinterlegt hat.")}
<h2>PSK</h2>
{pic("psk", "", 72)}
{points("Unter <b>Alle Signale</b> steht, wer zu hören ist. Ein Klick auf eine Zeile stellt darauf ein. Grün markiert sind CQ-Rufe. PSK31 heißt hier BPSK31.",
        "Text in das Feld <b>Senden</b> tippen oder <b>F1</b> bis <b>F8</b> verwenden. Rufzeichen im empfangenen Text anklicken übernimmt sie ins Log.",
        "Die ALC darf sich bei PSK <b>gar nicht bewegen</b>, sonst wird das Signal breit und stört andere.")}
<h2>RTTY</h2>
{pic("rtty", "", 72)}
{points("Im Wasserfall auf ein Signal klicken. Passt es, zeigt das Kreuz rechts zwei Linien im rechten Winkel.",
        "Kommt nur Unsinn, zuerst <b>Reverse</b> versuchen, dann eine andere Shift.",
        "Bedient wird das Senden wie bei PSK. RTTY sendet ununterbrochen mit voller Leistung, 50 % sind für die meisten Geräte genug.")}"""),
        ("DIGI-MODES: WSPR und FST4W", f"""
<p><b>WSPR und FST4W:</b> Das sind Baken, keine QSOs. Mit wenig Leistung sendet die Station Rufzeichen, Locator und Leistung, dazwischen zeigt sie, wer zu hören war. Im Tab <b>DIGI-MODES</b> in der Liste <b>WSPR</b> oder <b>FST4W</b> wählen.</p>
{pic("wspr", "", 84)}
{points("Leistung und Anteil der Aussendungen wählen (üblich sind 20 %), dann <b>Bake senden</b> einschalten. EasyRIG stellt das Funkgerät für die Aussendung auf diese Leistung und danach wieder zurück. Die Leistung steht in der Meldung und muss daher stimmen; eine Endstufe hinter dem Gerät wird nicht berücksichtigt. Eine WSPR-Aussendung dauert 111 Sekunden, FST4W mit 5 Minuten braucht 287 Sekunden und dafür eine längere längste Sendezeit in den Einstellungen.",
        "Die Bake arbeitet nur, solange derjenige, der sie eingeschaltet hat, diese Seite offen hat. Sie endet, wenn eine Stunde lang niemand etwas auf der Seite bewegt hat und wenn die Frequenz verstellt wird.",
        "<b>An WSPRnet melden</b> ist anfangs aus. Eingeschaltet schickt EasyRIG jede gehörte Bake zusammen mit deinem Rufzeichen und dem Locator der Station an wsprnet.org, wo es jeder sehen kann. <b>Wer hat mich gehört?</b> öffnet die Suche dort. Was sich nicht zustellen lässt, wird eine Stunde lang noch einmal versucht.")}"""),
        ("SSTV und FreeDV", f"""
<h2>SSTV: Bilder über Funk</h2>
{pic("sstv", "", 48)}
{points("Bilder beginnen von selbst, die Betriebsart wird erkannt. <b>Einstellen</b> korrigiert die Frequenz, auch mitten im Bild.",
        "Zum Senden <b>Bild wählen</b>, ein Bild aus dem <b>Album</b> oder <b>Von der Webcam</b>. Text und Vorlagen für CQ, Antwort und 73 sind schon da.",
        "Ein Bild dauert je nach Art zwischen 38 Sekunden und viereinhalb Minuten, bei voller Leistung. <b>Stopp (ESC)</b> bricht ab.",
        "<b>Auch ohne offenen Browser empfangen</b> sammelt Bilder, solange das Gerät auf einer Bildfrequenz steht. Die neuesten 300 bleiben gespeichert.")}
<h2>FreeDV: digitale Sprache</h2>
{pic("freedv", "", 52)}
{points("Steht dort „höher“ oder „tiefer drehen“, langsam nachstimmen, bis das Feld grün wird. Das Signal muss auf 30 Hz genau stimmen.",
        "Nach einigen Sekunden erscheint das Rufzeichen. Mit <b>SSB</b> hörst du das Signal unverändert.",
        "Gesendet wird wie in SSB mit <b>Mic</b> und <b>PTT</b>. Nach dem Loslassen geht noch kurz der Schluss mit deinem Rufzeichen hinaus.")}"""),
        ("Winlink: E-Mail über Funk", f"""
<p>Dafür brauchst du ein kostenloses Konto auf <a href="https://www.winlink.org/user">winlink.org</a>. Rufzeichen und Passwort trägst du unter <b>Einstellungen &gt; Winlink</b> ein. Jeder Benutzer hat sein eigenes Postfach.</p>
{pic("winlink", "", 74)}
{points("<b>Neue Nachricht</b> schreiben. Sie wartet danach im <b>Postausgang</b>.",
        "Rechts oben den Weg wählen: <b>Telnet</b> geht über das Internet, VARA, ARDOP, PACTOR und Packet Radio gehen über Funk. Zu sehen ist nur, was ein Admin unter <b>Modems</b> eingeschaltet hat.",
        "Bei Funk die Gegenstation wählen. Die Taste neben <b>Verbinden</b> zeigt die Stationen als Liste oder Karte. <b>Chance</b> ist die geschätzte Wahrscheinlichkeit, sie zu dieser Stunde zu erreichen.",
        "Zuerst hören, ob der Kanal frei ist, dann <b>Verbinden</b>. EasyRIG sendet, was wartet, und holt neue Nachrichten.", kind="ol")}
<h2>Formulare und Position</h2>
<p><b>Formulare</b> öffnet die Vorlagen von Winlink. Ausfüllen und darin auf <b>Submit</b> klicken. EasyRIG zeigt die fertige Nachricht, bevor sie in den Postausgang kommt. Daneben gibt es Tasten für den Positionsbericht und das Adressbuch.</p>
<h2>Mehrere Rufzeichen</h2>
<p>Mit <b>+</b> legst du weitere Profile an, etwa für eine Hilfsorganisation. Jedes hat ein eigenes Postfach. Das gewählte Profil ist auch das Rufzeichen auf dem Band.</p>
<div class="box"><p>Bei PACTOR stehen während der Verbindung Level und Geschwindigkeit da. Den Sendepegel für VARA und ARDOP stellst du rechts unter <b>Pegel</b> ein. VARA und Packet Radio sind bisher nur ohne echtes Funkgerät getestet, also bitte mit kleiner Leistung beginnen.</p></div>"""),
        ("DX-Cluster, xOTA und Funkwetter", f"""
<h2>DX-Cluster</h2>
{pic("dx", "", 92)}
{points("Ein Klick auf die gelbe <b>Frequenz</b> stellt den Transceiver ein und übernimmt das Rufzeichen ins Log. Öffnest du danach die Seite der Betriebsart, bleibt die Frequenz des Spots.",
        "Die Lupe öffnet die Station auf QRZ.com. Grüne Zeilen sind an diesem Tag auf diesem Band schon gearbeitet.",
        "Das Trichterzeichen öffnet die Filter, <b>Filter speichern</b> merkt sie sich unter einem Namen.",
        "<b>Karte</b> zeigt die Spots mit Dämmerungslinie. Rot heißt neues Land, blau neu auf diesem Band oder in dieser Betriebsart.")}
{pic("dxmap", "", 62)}
<h2>xOTA</h2>
<p>Hier stehen Aktivierungen von BOTA, POTA, SOTA, TOTA und WWFF. Ein Klick auf die Frequenz stellt ein und trägt auch die Referenz ins Log ein. Ein Klick auf die Referenz öffnet ihre Seite.</p>
{pic("xota", "", 74)}
<h2>Funkwetter</h2>
<p>Die Tabelle schätzt, wie gut die Bänder an deinem Standort bei Tag und Nacht gehen. Daneben stehen Sonnenflecken, Flux und Magnetfeld, darunter Verlauf und Vorhersage. Das Bild der Sonne lässt sich als Film abspielen.</p>
{pic("weather", "", 78)}"""),
        ("Logbuch und Awards", f"""
<h2>Logbuch</h2>
{pic("logbook", "", 74)}
{points("Suchen nach Rufzeichen, Band, Betriebsart und Datum. Der Stift ändert ein QSO, das rote X löscht es.",
        "Die Zeichen bei jedem QSO zeigen, ob es bei LoTW, Wavelog, Club Log oder QRZ.com angekommen ist. Ein Klick überträgt es. Die Zugänge trägst du unter <b>Einstellungen &gt; Third Party Integration</b> ein.",
        "<b>An alle Dienste übertragen</b> sendet alles, was noch fehlt. <b>LoTW-Bestätigungen holen</b> fragt nach neuen Bestätigungen.",
        "<b>Import / Export</b> liest ADIF und Cabrillo und schreibt ADIF, Cabrillo und CSV. Vorhandene QSOs werden nicht doppelt eingetragen.",
        "<b>Karte</b> öffnet den QSO-Atlas als Weltkarte oder mit deinem Standort in der Mitte.")}
{pic("logbookmap", "", 62)}
<p>In einer Klubstation wählst du über dem Log-Fenster, ob ein QSO in dein eigenes Logbuch oder in das der Klubstation kommt.</p>
<h2>Awards</h2>
{pic("awards")}
<p>Links den Award wählen, zum Beispiel DXCC, WAZ oder POTA. Grün ist bestätigt, blau gearbeitet und noch nicht bestätigt. Ein Klick auf ein Feld zeigt die QSOs dazu. Unter <b>Bestätigt durch</b> legst du fest, was als Bestätigung zählt.</p>"""),
        ("Rotor, Antenne, Webcam", f"""
<div style="display:grid;grid-template-columns:56mm 1fr;gap:7mm;align-items:start"><div>{pic("side")}</div><div>
<h2 style="margin-top:0">Rotor</h2>
{points("Ein <b>Klick in den Kompass</b> dreht dorthin. Der helle Sektor zeigt die Keule der Antenne.",
        "Die sechs Tasten darunter sind deine Lieblingsrichtungen. Namen und Richtung änderst du in den Einstellungen unter <b>Rotor</b>.",
        "Unter <b>Grad / Locator</b> eine Richtung wie 120 oder einen Locator wie PM95 eingeben und ENTER drücken.",
        "Die rote Taste <b>stoppt</b>, das blaue <b>P</b> fährt in die Parkposition.",
        "Der orange Bogen außen ist die Überlappung des Rotors.")}
<h2>Ultrabeam und SteppIR</h2>
{points("<b>Normal</b>, <b>180°</b> und <b>Bi-Dir</b> ändern die Strahlrichtung.",
        "<b>Folgt dem Transceiver</b> stimmt die Antenne nach, wenn du die Frequenz wechselst. Mit den Tasten von −100 bis +100 kHz verstellst du sie von Hand.",
        "<b>Offset</b> gleicht eine dauerhafte Verstimmung aus, etwa durch Eis.",
        "<b>Einfahren</b> zieht die Elemente ein, zum Beispiel vor einem Sturm.")}
<div class="box"><p>Solange sich die Elemente bewegen, sendet EasyRIG nicht.</p></div>
</div></div>
<h2>Webcam</h2>
<p>Eine oder zwei USB-Kameras zeigen Funkgerät und Antenne. Ein Klick auf <b>WEBCAM</b> öffnet sie als Fenster über der aktuellen Seite, ein zweiter schließt es. So läuft eine Sendung weiter, während du zuschaust. An der Titelzeile verschiebst du das Fenster, an der Ecke rechts unten machst du es größer. Bilder werden nur übertragen, solange jemand zuschaut. Anfangs sehen sie nur Admins, das lässt sich in den Einstellungen ändern.</p>
{pic("webcam", "", 42)}"""),
        ("Einstellungen", f"""
<p>Das Zahnrad rechts oben öffnet sie. Normale Benutzer sehen nur <b>Mein Account</b>, alles andere ist Sache der Admins.</p>
{table(("Punkt", "Wofür"), (
    ("Mein Account", "Rufzeichen und Name, Passwort, Mausrad, Zugänge zu QRZ.com, HamQTH, LoTW, Wavelog und Club Log (<b>Third Party Integration</b>), Winlink"),
    ("Station", "Standort und IARU-Region, Antenne, Audio und Spektrum, Benutzer, DX-Cluster, Modems, Rotor, Senden und Schutz, Transceiver"),
    ("SYSTEM", "Updates, Auslastung, Neustart und Terminal, Anmeldungen, Backup, E-Mail-Versand, Netzwerk und Remotebetrieb, Webcam, Zertifikat")))}
<h2>Benutzer</h2>
{pic("users", "", 86)}
{table(("Rolle", "Was sie darf"), (
    ("Besitzer", "das erste Konto aus der Einrichtung, hat immer alle Rechte"),
    ("Admin", "alle Einstellungen, auf allen Bändern senden, kein Zeitlimit"),
    ("Benutzer", "funken auf den Bändern, die ihm erlaubt sind, mit eigenem Logbuch, dem der Klubstation oder beiden"),
    ("QSL-Manager", "alle Logbücher ansehen, bearbeiten, importieren und exportieren. Löschen können nur Admins."),
    ("Klubstation", "steht für das gemeinsame Logbuch. Ohne Passwort kann sich niemand damit anmelden.")))}
<p>Unter <b>Zugriff</b> legst du für jeden fest, ob er sich lokal, von außen (remote) oder von beiden Seiten anmelden darf.</p>
<h2>Von unterwegs</h2>
<p>Der Zugriff von außen ist anfangs ausgeschaltet. Ein Admin schaltet ihn unter <b>SYSTEM &gt; Netzwerk und Remotebetrieb</b> ein. Verwende dafür ein <b>VPN</b> wie WireGuard oder Tailscale. Muss es eine Portfreigabe am Router sein, dann nur mit dem <b>zweiten Schritt (2FA)</b>: Jeder richtet ihn unter <b>Passwort</b> mit einer App am Handy ein, und ein Admin schaltet <b>Aus dem Internet nur mit Bestätigungscode anmelden</b> ein.</p>
<div class="box"><p><b>Bei WireGuard braucht jedes Gerät einen eigenen Zugang</b>, auch PC und Handy derselben Person. Verwenden zwei Geräte dieselbe Konfiguration, hängt EasyRIG bei beiden.</p></div>
<h2>Updates und Sicherung</h2>
<p>Admins sehen nach dem Anmelden, wenn es etwas Neues gibt. <b>SYSTEM &gt; Update installieren</b> genügt, Einstellungen und Logbuch bleiben. Einmal am Tag sichert EasyRIG alles am Gerät, mit einem USB-Stick zusätzlich auf diesen.</p>"""),
        ("Wenn etwas nicht klappt", f"""<div class="tight">
{table(("Problem", "Lösung"), (
    ("Kein Ton", "In der Kopfzeile das Lautsprecherzeichen prüfen und einmal auf die Seite klicken, denn Browser erlauben Ton erst nach einem Klick. Danach <b>Lautstärke</b> bei Computer Audio und die Soundkarte unter <b>Audio und Spektrum</b> prüfen."),
    ("PTT ist grau", "Ist <b>Mic</b> eingeschaltet? Ist Senden erlaubt, und passen Band und Betriebsart? Steht darüber eine Meldung, zuerst diese bestätigen."),
    ("Transceiver nicht verbunden", "Ist er eingeschaltet und das USB-Kabel in Ordnung? Andere Programme, die CAT verwenden, beenden. Der Anschluss steht unter <b>Einstellungen &gt; Transceiver</b>."),
    ("FT8 dekodiert nichts", "Uhrzeit des Computers, Frequenz und Empfangspegel rechts unter <b>Pegel</b> prüfen."),
    ("Es wird gesendet, aber ohne Leistung", "Beim FTDX10 und FTDX101 muss für DATA <b>REAR SELECT</b> auf <b>USB</b> stehen. Den Pegel bei <b>Senden</b> prüfen."),
    ("Anmelden geht nicht", "Steht dort, dass die Station verwendet wird, warte, bis sie frei ist. Nach mehreren falschen Passwörtern musst du kurz warten."),
    ("Seite bleibt von unterwegs hängen", "Hat jedes Gerät seinen eigenen VPN-Zugang? Sonst die Seite neu laden."),
    ("Etwas anderes", "Ein Admin speichert unter <b>SYSTEM &gt; Protokoll</b>, was EasyRIG gemeldet hat. Es enthält Rufzeichen und Netzwerkadressen, aber keine Passwörter.")), "52mm")}
<h2>Tasten auf einen Blick</h2>
{table(("Taste", "Wirkung"), (
    ("Pfeil nach oben", "PTT, solange sie gedrückt ist"), ("ESC", "Senden sofort beenden"), ("F1 bis F8", "Texte senden: CW, PSK, RTTY. Bei CW auch F9, antworten"), ("← →", "Paddle oder Handtaste auf der Seite CW, wenn eingeschaltet"), ("ENTER", "Eingabe im Feld Rufzeichen ausführen"), ("Mausrad", "Frequenz, Regler und Filter verstellen; auf Karten mit STRG (am Mac COMMAND) zoomen"), ("Rechtsklick", "weitere Betriebsarten, Seite in eigenem Fenster, CW-Sendefenster leeren")), "52mm")}
<p>Die Installation beschreibt die <b>Installationsanleitung</b>. Mehr zu Anschlüssen und Modems steht in der <a href="https://github.com/AlpineRadioWaves/EasyRIG/blob/main/INSTALL.md#deutsch">ausführlichen Anleitung auf GitHub</a>. Ausprobieren ohne Funkgerät geht in der <a href="https://alpineradiowaves.github.io/EasyRIG/">Demo</a>. Fehler bitte unter <a href="https://github.com/AlpineRadioWaves/EasyRIG/issues">Issues</a> melden. 73!</p></div>"""),
    ])


def english():
    pic = lambda name, caption="", width=100: fig("en", name, caption, width)
    return chapters("Contents", [
        ("Overview", f"""
<p>EasyRIG runs on a small computer beside the radio. Everything is operated in the browser, on a PC, tablet or phone. The radio can still be used locally at the same time: whoever turns the knob sees it in the browser as well.</p>
{pic("overview", "The page PHONE. The pictures in this manual come from the simulation, signals and callsigns are invented.")}
{table(("No.", "What it is"), (
    ("<b>1</b>", "<b>Tabs:</b> the modes on the left of the line, on the right the pages for spots, propagation, logbook and awards. A right-click on DX-CLUSTER, XOTA, PROPAGATION, LOGBOOK, AWARDS or WEBCAM opens the page in a window of its own, for example for a second screen."),
    ("<b>2</b>", "<b>Top line:</b> switching the transceiver on and off, its state, your callsign and who else is at the station, sound in the browser, light or dark background, language, signing out"),
    ("<b>3</b>", "<b>Settings</b>"),
    ("<b>4</b>", "<b>Frequency</b> of VFO A and VFO B, beside them the S-meter. While transmitting it shows power, SWR and ALC."),
    ("<b>5, 6</b>", "<b>Band, mode, VFO and split</b>"),
    ("<b>7</b>", "<b>Computer audio:</b> what happens in the browser, which is volume, microphone, compressor and equalizer"),
    ("<b>8</b>", "<b>Transceiver:</b> the controls of the radio. Only what your radio can do is shown."),
    ("<b>9</b>", "<b>Filter, shift and notch</b>"),
    ("<b>10</b>", "<b>Spectrum and waterfall</b>"),
    ("<b>11</b>", "<b>Log QSO</b>"),
    ("<b>12</b>", "<b>Weather, sunrise, time:</b> a click on the weather opens forecast and rain radar, one on the clock the map of the time zones."),
    ("<b>13</b>", "<b>Rotator and antenna</b>, if set up"),
    ("<b>14</b>", "<b>PTT</b>, the transmit button")), "16mm")}"""),
        ("Logging in and out", f"""
{points("Open the address of the station in the browser, at home usually <b>https://easyrig.local</b>. If the browser warns about the certificate, this is because EasyRIG issues it itself. In your home network that is fine.",
        "Enter user name (usually your callsign) and password. Please switch on staying logged in only on your own devices.",
        "The first time an <b>assistant</b> leads through location, transceiver, sound, rotator and antenna. Every step can be skipped.")}
<h2>When the station is in use</h2>
<p>The login page shows who is using the station. Depending on the settings, an administrator and a user may be logged in at the same time, or only one person. In the second case the fields appear as soon as the station is free. Once you are logged in, the top line shows who else is there.</p>
<h2>Logging out</h2>
{points("The sign with the door at the top right logs you out. Administrators can also power off the computer with it. If you like, the antenna goes in, the rotator turns to its parking position and the radio goes off first. After that the computer can only be switched on again on site.",
        "If you just close the page, the station is free again after 2 minutes.",
        "If <b>Log out when inactive</b> is switched on, EasyRIG asks “Are you still there?” one minute before. One click is enough to stay logged in.",
        "If there is a <b>maximum time</b>, the top line shows what is left. It is only for users who come from outside, not for administrators.")}
<div class="box"><p><b>Forgotten your password?</b> If sending email is set up, EasyRIG sends a code. Otherwise ask an administrator, or use this command on the computer of the station: <code>sudo bash /opt/easyrig/install.sh --reset-password</code>.</p></div>
<h2>Switching the transceiver on</h2>
<p>The switch in the top line turns the radio on and off if it can do that by CAT. EasyRIG asks before switching off. Make sure that nobody else is at the station.</p>"""),
        ("Operating the transceiver", f"""
{pic("rig", "", 54)}
{table(("What you want", "How to do it"), (
    ("Change the frequency", "Turn the <b>mouse wheel</b> over the digit that should change, or tap its top or bottom. To type it, click <b>kHz</b>, enter the frequency in kHz and press ENTER."),
    ("Change the band", "Click the band. In the digital modes EasyRIG sets the usual frequency at once."),
    ("Mode", "Click the button. A <b>right-click</b> or a long press shows more, for example CW-L or DATA-FM."),
    ("Change the VFO", "<b>VFO A</b> or <b>VFO B</b>. <b>A=B</b> makes both equal. With <b>SPLIT</b>, RX and TX show which VFO receives and which one transmits."),
    ("Filter, shift, notch", "Use the mouse wheel over the field or drag in the picture: the edges for the width, the area for the shift, the notch for the notch. The round arrow goes back to the usual value. <b>DNF</b> is the automatic notch."),
    ("Knobs", "Use the mouse wheel or drag them. The small switches beside them turn a function on (green) or off (red)."),
    ("Make room", "<b>Fold</b> turns the large panel into one line. Each page remembers it."))) }
<p>If the mouse wheel turns the wrong way, flip the switch under <b>Settings &gt; My account &gt; Mouse wheel</b>.</p>
<h2>Spectrum and waterfall</h2>
{points("A <b>click</b> in the picture tunes the transceiver there, the <b>mouse wheel</b> tunes in small steps.",
        "The list at the bottom left sets the width. <b>Centre</b> keeps your frequency in the middle, with <b>Fixed</b> the section stays where it is. <b>2D</b> and <b>3D</b> change the look.",
        "<b>DX-Cluster</b> and <b>xOTA</b> show callsigns in it. A click on one of them tunes to it and opens the page for its mode.",
        "<b>Brightness</b> and <b>Contrast</b> are on Auto. Drag them or use the mouse wheel to set them yourself.",
        "The switch <b>Spectrum / Audio</b> shows the waterfall of the sound instead.")}"""),
        ("Talking", f"""
<div class="box r"><p><b>Transmitting is locked at first.</b> An administrator allows it under <b>Settings &gt; Transmit and safety</b>. The first time, please start with a dummy load and low power, and stay near the radio.</p></div>
{points("At <b>Computer audio</b> switch <b>Mic</b> on and allow the browser to use the microphone.",
        "Talk and set <b>Mic gain</b> so that the meter beside it stays green.",
        "Hold <b>PTT</b> or the <b>up arrow key</b>. Letting go means receive. With <b>latch</b> one press starts and another one ends the transmission.",
        "Watch power, SWR and ALC. The ALC should only just move. <b>ESC</b> stops transmitting at once.", kind="ol")}
<h2>Equalizer</h2>
<p>The sign <b>EQ</b> opens it. With <b>Record a sample</b> and <b>Listen</b> you adjust your voice without transmitting. The points on the line can be dragged. Settings can be saved as a profile, for example one for DX and one for a ragchew.</p>
<h2>What EasyRIG watches while you transmit</h2>
{table(("Protection", "Effect"), (
    ("SWR too high", "Transmitting stops and stays locked until you confirm the message."),
    ("Connection lost", "The radio goes to receive after about one second."),
    ("Transmitting too long", "It ends after the time that has been set. The PTT button shows what is left."),
    ("Wrong band", "It transmits only on bands that an administrator has allowed, and inside the band limits. Close to the limit EasyRIG warns.")))}
<div class="box"><p>Also set the time-out timer (TOT) at the radio itself. It still works if the computer fails. The operator at the key always remains responsible.</p></div>
{pic("safety", "Settings, Transmit and safety. The power can be limited for each mode separately.")}"""),
        ("Logging QSOs", f"""
{pic("log")}
{points("Type the <b>callsign</b>. Name, location and locator come from your log or from QRZ.com and HamQTH, if you have entered accounts there. Above it are country, distance, direction and the local time of the other station.",
        "EasyRIG fills in time, band, frequency and mode. Add the report and <b>Save</b>.",
        "<b>Short path</b> and <b>Long path</b> turn the rotator to the other station.",
        "<b>Spot</b> reports the station to the DX cluster. Nothing is sent until you click <b>Send spot</b> in the window.",
        "A green tick beside a callsign means: already in the log. Bright is for this band and this mode, pale for the same mode on another band.")}
<h2>Text commands</h2>
<p>The field <b>Callsign</b> also takes commands. They count only after ENTER and are not saved:</p>
{table(("Type", "What it does"), (("160, 80, 40 … 144, 432", "change to this band"), ("14234.4 or 7100", "to this frequency in kHz"), ("CW, SSB, USB, LSB, AM, FM", "change the mode"), ("MIC, NOMIC", "microphone on or off"), ("SYNCALL", "send missing QSOs to all services that are set up, after a question"), ("GETLOTW", "fetch new confirmations from LoTW"), ("ABOUT, SET", "open ABOUT or the settings"), ("TEXT", "show this list"), ("EASYRIG", "switch on the test mode")), "56mm")}
<h2>Test mode</h2>
<p>Type <b>easyrig</b> as the callsign and press ENTER. Now you can try out everything safely: reception, frequency, rotator and antenna are real, but nothing is transmitted, saved or uploaded. A striped bar reminds you of it. <b>End test mode</b> switches it off.</p>
<h2>Leading a net</h2>
{points("On the page PHONE switch from <b>QSO</b> to <b>NET</b>, enter a name and press <b>Start net</b>.",
        "Type the callsign of each station that checks in and press ENTER.",
        "<b>Done, next station</b> goes on, <b>Later</b> puts a station at the end. The sign with the door checks it out.",
        "<b>Next round</b> begins again with everybody. <b>End net</b> puts each station into the log once.", kind="ol")}"""),
        ("CW", f"""
{pic("cw", "", 84)}
<h2>Reading</h2>
{points("The field <b>Receive</b> shows the text of the strongest signal and, after a few seconds, its speed. A click in the waterfall reads another signal, <b>Strongest signal</b> goes back.",
        "<b>Zero in</b> puts the radio exactly on the signal, <b>Zero in automatically</b> does it by itself. After you have transmitted, the automatic rests so that you do not run away from the frequency.",
        "A click on a callsign puts it into the log.")}
<h2>Sending</h2>
{points("Type text and click <b>Send</b>, or press one of the keys <b>F1</b> to <b>F9</b>. F1 calls CQ, F9 answers the station in the log form. <b>Edit texts</b> changes them.",
        "<b>Stop (ESC)</b> ends it at once. A right-click in the sending window clears it.",
        "With <b>Keys ← →</b> you send by hand, as a paddle (iambic A or B) or a straight key. You hear the sidetone at once, the radio follows a little later.",
        "With <b>Practice</b> switched on you hear everything, but nothing is transmitted.")}"""),
        ("DIGI-MODES: FT8, FT4, FT2", f"""
<p>The tab <b>DIGI-MODES</b> holds FT8, FT4, FT2, JT9, JT65, FST4, Q65, JS8call, PSK, RTTY, WSPR and FST4W. Choose the mode in the list on the left below the transceiver panel. EasyRIG sets the frequency and DATA, and receiving begins by itself. Next time the tab opens the mode you used last. The list is locked while transmitting.</p>
{pic("ft8")}
{points("With a dummy load press <b>Tune</b> two or three times. <b>Auto-Level</b> finds the level that keeps the ALC below 5 % and remembers it for each band.",
        "A <b>double click</b> on a station starts the QSO. The sequence goes on by itself. A click in the waterfall sets the frequency for receiving and transmitting, with the Shift key only the one for transmitting.",
        "<b>Call CQ</b> calls yourself. <b>Enable Tx</b> switches transmitting on and off, <b>Stop transmitting</b> ends it at once.",
        "When the QSO is done, EasyRIG asks whether to log it. With <b>Save QSOs automatically</b> this happens by itself after a few seconds.", kind="ol")}
<p>On the left are all stations, on the right only those on your receive frequency and those who call you. Green is a CQ call, <b>new</b> means that you do not have this country yet.</p>
<div class="box"><p><b>The clock has to be right</b>, to about one second. The computer of the station normally gets the time from the internet.</p></div>
<h2>Fully automatic</h2>
<p><b>Answer CQ</b> answers CQ calls on its own, <b>Call CQ</b> calls itself. Both end after six minutes without input and when nobody has the page open any more. Mind the rules of your country for automatic transmissions.</p>
<h2>Slow modes</h2>
<p><b>JT9, JT65, FST4 and Q65</b> are operated in the same way, but a period mostly lasts 60 seconds, so a QSO takes about six minutes. For FST4 and Q65 the length of a period is chosen beside the mode, for Q65 also the distance of the tones from A (narrow, for short wave) to E (wide, for the microwave bands). Both stations need the same setting. The radio transmits for up to 110 seconds at a time: reduce the power, and the longest transmission time in the settings must not be shorter. Without any input transmitting stops after ten periods, but not before six minutes.</p>
<h2>DXpeditions</h2>
{points("<b>Hound</b> calls a Fox, <b>SuperHound</b> a SuperFox. First set the frequency the DXpedition has announced, then double-click the Fox.",
        "With <b>Fox</b> you are the DXpedition yourself and work up to five stations at the same time. Finished QSOs go into the log without asking. A Fox does not transmit on the usual FT8 frequencies.")}"""),
        ("DIGI-MODES: JS8call, PSK, RTTY", f"""
<h2>JS8call: typed messages with weak signals</h2>
{pic("js8", "", 88)}
{points("Click a station on the left, write, ENTER. Beside it you see how long the transmission takes. <b>ESC</b> stops at once.",
        "<b>Call CQ</b> calls everybody, <b>Who hears me?</b> sends a beacon. To <b>SNR?</b>, <b>GRID?</b> and the other questions the other station answers by itself.",
        "All five speeds are always received, the buttons at the top only choose the one you send with.",
        "<b>Answer automatically</b>, <b>Relay</b> and <b>Beacon</b> are off at first. They only work while you have the page open, and switch off after an hour without input.",
        "The <b>Mailbox</b> shows messages that somebody has left for you or for others.")}
<h2>PSK</h2>
{pic("psk", "", 72)}
{points("<b>All signals</b> lists everybody who is heard. A click on a line tunes to it. Green ones call CQ. PSK31 is called BPSK31 here.",
        "Type text into the field <b>Send</b> or use <b>F1</b> to <b>F8</b>. A click on a callsign in the received text puts it into the log.",
        "With PSK the ALC must <b>not move at all</b>, or the signal gets wide and disturbs others.")}
<h2>RTTY</h2>
{pic("rtty", "", 72)}
{points("Click a signal in the waterfall. When it fits, the cross on the right shows two lines at right angles.",
        "If you only get nonsense, try <b>Reverse</b> first, then another shift.",
        "Sending works as with PSK. RTTY transmits full power without a pause, 50 % is enough for most radios.")}"""),
        ("DIGI-MODES: WSPR and FST4W", f"""
<p><b>WSPR and FST4W:</b> these are beacons, not QSOs. With little power the station sends callsign, locator and power, and in between it shows whoever has been heard. Choose <b>WSPR</b> or <b>FST4W</b> in the list on the page <b>DIGI-MODES</b>.</p>
{pic("wspr", "", 84)}
{points("Choose the power and the share of sending (20 % is usual), then switch on <b>Send beacon</b>. EasyRIG sets the radio to this power for the transmission and back afterwards. The message tells the power, so it has to be right; an amplifier behind the radio is not taken into account. A WSPR transmission lasts 111 seconds, FST4W with 5 minutes needs 287 seconds and with it a longer longest transmission time in the settings.",
        "The beacon only works while whoever has switched it on has this page open. It ends when nobody has touched the page for an hour and when the frequency is changed.",
        "<b>Report to WSPRnet</b> is off at first. Switched on, EasyRIG sends every beacon heard to wsprnet.org together with your callsign and the locator of the station, where everybody can see it. <b>Who heard me?</b> opens the search there. What cannot be delivered is tried again for an hour.")}"""),
        ("SSTV and FreeDV", f"""
<h2>SSTV: pictures by radio</h2>
{pic("sstv", "", 48)}
{points("Pictures begin by themselves, the mode is recognised. <b>Tune in</b> corrects the frequency, also in the middle of a picture.",
        "To send, <b>Choose picture</b>, take one from the <b>Album</b> or <b>From the webcam</b>. Text and templates for CQ, answer and 73 are already there.",
        "Depending on the mode, a picture takes between 38 seconds and four and a half minutes at full power. <b>Stop (ESC)</b> ends it.",
        "<b>Also receive without an open browser</b> collects pictures as long as the radio is on a picture frequency. The latest 300 are kept.")}
<h2>FreeDV: digital voice</h2>
{pic("freedv", "", 52)}
{points("If the page says to tune higher or lower, turn slowly until the field gets green. The signal has to be right to within 30 Hz.",
        "After some seconds the callsign appears. With <b>SSB</b> you hear the signal as it is.",
        "Transmit as in SSB with <b>Mic</b> and <b>PTT</b>. After you let go, a short ending with your callsign is still sent.")}"""),
        ("Winlink: email by radio", f"""
<p>You need a free account at <a href="https://www.winlink.org/user">winlink.org</a>. Enter callsign and password under <b>Settings &gt; Winlink</b>. Every user has a mailbox of his own.</p>
{pic("winlink", "", 74)}
{points("Write a <b>New message</b>. It then waits in the <b>Outbox</b>.",
        "Choose the way at the top right: <b>Telnet</b> uses the internet, VARA, ARDOP, PACTOR and packet radio go by radio. You only see what an administrator has switched on under <b>Modems</b>.",
        "For radio, choose the station to call. The button beside <b>Connect</b> shows the stations as a list or map. <b>Chance</b> is the estimated probability to reach them at this hour.",
        "First listen whether the channel is free, then <b>Connect</b>. EasyRIG sends what is waiting and fetches new messages.", kind="ol")}
<h2>Forms and position</h2>
<p><b>Forms</b> opens the templates of Winlink. Fill one in and click <b>Submit</b> in it. EasyRIG shows the finished message before it goes to the outbox. Beside it are buttons for the position report and the address book.</p>
<h2>Several callsigns</h2>
<p>With <b>+</b> you add more profiles, for example for a relief organisation. Each has a mailbox of its own. The chosen profile is also the callsign on the air.</p>
<div class="box"><p>With PACTOR you see the level and the speed during the connection. The transmit level for VARA and ARDOP is on the right under <b>Levels</b>. VARA and packet radio have only been tested without a real radio so far, so please start with low power.</p></div>"""),
        ("DX cluster, xOTA and propagation", f"""
<h2>DX cluster</h2>
{pic("dx", "", 92)}
{points("A click on the yellow <b>frequency</b> tunes the transceiver and puts the callsign into the log. If you then open the page of the mode, the frequency of the spot stays.",
        "The magnifying glass opens the station at QRZ.com. Green lines have already been worked on this day and band.",
        "The funnel opens the filters, <b>Save filter</b> keeps them under a name.",
        "<b>Map</b> shows the spots with the grey line. Red means a new country, blue new on this band or in this mode.")}
{pic("dxmap", "", 62)}
<h2>xOTA</h2>
<p>Here you find activations of BOTA, POTA, SOTA, TOTA and WWFF. A click on the frequency tunes to it and also puts the reference into the log. A click on the reference opens its page.</p>
{pic("xota", "", 74)}
<h2>Propagation</h2>
<p>The table estimates how well the bands work at your location by day and by night. Beside it are sunspots, flux and the geomagnetic field, below the trend and the forecast. The picture of the sun can be played as a film.</p>
{pic("weather", "", 78)}"""),
        ("Logbook and awards", f"""
<h2>Logbook</h2>
{pic("logbook", "", 74)}
{points("Search by callsign, band, mode and date. The pencil changes a QSO, the red X deletes it.",
        "The signs at each QSO show whether it has arrived at LoTW, Wavelog, Club Log or QRZ.com. A click sends it. Enter the accounts under <b>Settings &gt; Third Party Integration</b>.",
        "<b>Send to all services</b> sends everything that is missing. <b>Fetch LoTW confirmations</b> asks for new confirmations.",
        "<b>Import / Export</b> reads ADIF and Cabrillo and writes ADIF, Cabrillo and CSV. QSOs that are already there are not entered twice.",
        "<b>Map</b> opens the QSO atlas as a world map or with your location in the middle.")}
{pic("logbookmap", "", 62)}
<p>At a club station you choose above the log form whether a QSO goes into your own logbook or into that of the club station.</p>
<h2>Awards</h2>
{pic("awards")}
<p>Choose the award on the left, for example DXCC, WAZ or POTA. Green is confirmed, blue is worked and not confirmed yet. A click on a field shows its QSOs. <b>Confirmed by</b> sets what counts as a confirmation.</p>"""),
        ("Rotator, antenna, webcam", f"""
<div style="display:grid;grid-template-columns:56mm 1fr;gap:7mm;align-items:start"><div>{pic("side")}</div><div>
<h2 style="margin-top:0">Rotator</h2>
{points("A <b>click in the compass</b> turns it there. The bright sector shows the beam of the antenna.",
        "The six buttons below are your favourite directions. Change name and direction in the settings under <b>Rotor</b>.",
        "Under <b>Degrees / locator</b> enter a direction such as 120 or a locator such as PM95 and press ENTER.",
        "The red button <b>stops</b>, the blue <b>P</b> goes to the parking position.",
        "The orange arc outside is the overlap of the rotator.")}
<h2>Ultrabeam and SteppIR</h2>
{points("<b>Normal</b>, <b>180°</b> and <b>Bi-Dir</b> change the direction of the beam.",
        "<b>Follows transceiver</b> retunes the antenna when you change the frequency. With the buttons from −100 to +100 kHz you move it by hand.",
        "<b>Offset</b> corrects a lasting detuning, for example by ice.",
        "<b>Retract</b> pulls the elements in, for example before a storm.")}
<div class="box"><p>While the elements are moving, EasyRIG does not transmit.</p></div>
</div></div>
<h2>Webcam</h2>
<p>One or two USB cameras show the radio and the antenna. A click on <b>WEBCAM</b> opens them as a window over the current page, a second one closes it. So a transmission goes on while you are watching. Move the window by its headline and make it larger at its bottom right corner. Pictures are only transmitted while somebody is looking. At first only administrators see them, this can be changed in the settings.</p>
{pic("webcam", "", 42)}"""),
        ("Settings", f"""
<p>The gear at the top right opens them. Ordinary users only see <b>My account</b>, everything else is up to the administrators.</p>
{table(("Item", "What for"), (
    ("My account", "callsign and name, password, mouse wheel, accounts at QRZ.com, HamQTH, LoTW, Wavelog and Club Log (<b>Third Party Integration</b>), Winlink"),
    ("Station", "location and IARU region, antenna, audio and spectrum, DX cluster, modems, rotator, transceiver, transmit and safety, users"),
    ("SYSTEM", "updates, load, restart and terminal, certificate, backup, logins, network and remote operation, sending email, webcam")))}
<h2>Users</h2>
{pic("users", "", 86)}
{table(("Role", "What it may do"), (
    ("Owner", "the first account from the setup, always has every right"),
    ("Administrator", "all settings, transmit on all bands, no time limit"),
    ("User", "operate on the bands allowed to him, with his own logbook, that of the club station or both"),
    ("QSL manager", "view, edit, import and export all logbooks. Only administrators can delete them."),
    ("Club station", "stands for the common logbook. Without a password nobody can log in with it.")))}
<p>For each user you decide whether he may log in locally, from outside (remote) or both.</p>
<h2>From outside</h2>
<p>Access from outside is switched off at first. An administrator switches it on under <b>SYSTEM &gt; Network and remote operation</b>. Use a <b>VPN</b> such as WireGuard or Tailscale for it. If it has to be port forwarding at the router, then only with the <b>second step (2FA)</b>: everybody sets it up under <b>Password</b> with an app on the phone, and an administrator switches on <b>Log in from the internet only with a verification code</b>.</p>
<div class="box"><p><b>With WireGuard every device needs access of its own</b>, also the PC and the phone of the same person. If two devices use the same configuration, EasyRIG stands still on both.</p></div>
<h2>Updates and backup</h2>
<p>Administrators are told after logging in when there is something new. <b>SYSTEM &gt; Install update</b> is enough, settings and logbook stay. Once a day EasyRIG backs up everything on the device, and also on a USB stick if there is one.</p>"""),
        ("If something does not work", f"""<div class="tight">
{table(("Problem", "Solution"), (
    ("No sound", "Check the loudspeaker sign in the top line and click once on the page, because browsers only allow sound after a click. Then check <b>Volume</b> at Computer audio and the sound card under <b>Audio and spectrum</b>."),
    ("PTT is grey", "Is <b>Mic</b> switched on? Is transmitting allowed, and do band and mode fit? If there is a message above it, confirm that first."),
    ("Transceiver not connected", "Is it switched on and the USB cable in order? Close other programs that use CAT. The port is under <b>Settings &gt; Transceiver</b>."),
    ("FT8 decodes nothing", "Check the time of the computer, the frequency and the receive level at the right."),
    ("It transmits, but without power", "With the FTDX10 and FTDX101, <b>REAR SELECT</b> for DATA has to be on <b>USB</b>. Check the level for sending."),
    ("Logging in does not work", "If it says that the station is in use, wait until it is free. After several wrong passwords you have to wait for a short time."),
    ("The page stands still from outside", "Does every device have its own VPN access? Otherwise load the page again."),
    ("Something else", "Under <b>SYSTEM</b> an administrator can download the log of what EasyRIG has reported. It holds callsigns and network addresses, but no passwords.")), "52mm")}
<h2>Keys at a glance</h2>
{table(("Key", "Effect"), (
    ("Up arrow", "PTT, as long as it is held"), ("ESC", "stop transmitting at once"), ("F1 to F8", "send texts: CW, PSK, RTTY. In CW also F9, answer"), ("← →", "paddle or straight key on the page CW, if switched on"), ("ENTER", "carry out what is in the field Callsign"), ("Mouse wheel", "change frequency, knobs and filter; zoom on maps with CTRL (COMMAND on a Mac)"), ("Right-click", "more modes, page in a window of its own, clear the CW sending window")), "52mm")}
<p>The <b>installation guide</b> describes how to install it. More about connections and modems is in the <a href="https://github.com/AlpineRadioWaves/EasyRIG/blob/main/INSTALL.md">detailed guide on GitHub</a>. Try it without a radio in the <a href="https://alpineradiowaves.github.io/EasyRIG/">demo</a>. Please report errors under <a href="https://github.com/AlpineRadioWaves/EasyRIG/issues">Issues</a>. 73!</p></div>"""),
    ])


target.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    chromium = p.chromium.launch()
    build(chromium, target, DE, german(), data(pictures / "de-plain.jpg", "image/jpeg"))
    build(chromium, target, EN, english(), data(pictures / "en-plain.jpg", "image/jpeg"))
    chromium.close()

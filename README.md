# News Momentum

Mac-App, die morgens öffentliche Finanz-Schlagzeilen auswertet und die Aktien mit dem
positivsten Nachrichtenbild anzeigt – mit Kursverlauf der letzten 5 Handelstage und der
üblichen Tagesschwankung.

**Kein Anlagerat.** Die App misst nur Nachrichten-Stimmung; das sagt den Kursverlauf
nicht zuverlässig voraus.

## Updates

Die Datei `VERSION` enthält die aktuelle Versionsnummer. Die installierte App prüft beim
Start (und über Menü → „Nach Updates suchen …“, ⌘U), ob sie hier höher ist als die
installierte. Wenn ja, lädt sie den Code von `main`, baut die App mit `build_dmg.sh`
direkt auf dem Mac (Xcode Command Line Tools nötig) und ersetzt sich selbst.

Für ein Update also: Code ändern, `VERSION` erhöhen, auf `main` pushen.

## Selbst bauen

```bash
./build_dmg.sh        # benötigt macOS mit Xcode Command Line Tools
```

Einstellungen (Beobachtungslisten für DAX, NASDAQ und weitere Werte unter `groups`): `~/Library/Application Support/NewsMomentum/config.json`

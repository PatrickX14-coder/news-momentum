# News Momentum

Mac-App, die morgens öffentliche Finanz-Schlagzeilen auswertet und die Aktien mit dem
positivsten Nachrichtenbild anzeigt – mit Kursverlauf der letzten 5 Handelstage und der
üblichen Tagesschwankung.

**Kein Anlagerat.** Die App misst nur Nachrichten-Stimmung; das sagt den Kursverlauf
nicht zuverlässig voraus.

## Updates

Jede Änderung auf `main` wird von GitHub Actions auf einem Mac gebaut und als Release
veröffentlicht. Die installierte App prüft beim Start (und über Menü → „Nach Updates
suchen …“, ⌘U), ob es ein neueres Release gibt, und installiert es auf Wunsch selbst.

## Selbst bauen

```bash
./build_dmg.sh        # benötigt macOS mit Xcode Command Line Tools
```

Einstellungen (Beobachtungsliste usw.): `~/Library/Application Support/NewsMomentum/config.json`

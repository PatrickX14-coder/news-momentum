#!/bin/bash
# Wird vom Programmfenster aufgerufen: richtet den täglichen Lauf ein (Mo–Fr 08:00)
# und erstellt den Bericht. Die letzte Ausgabezeile ist der Pfad zur HTML-Datei.
HERE="$(cd "$(dirname "$0")" && pwd)"            # .../Contents/Resources
APPBIN="$HERE/../MacOS/NewsMomentum"
SCRIPT="$HERE/news_momentum.py"
LABEL="de.local.newsmomentum"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/NewsMomentum.log"
HOUR="${NEWSMOMENTUM_HOUR:-8}"
PY=/usr/bin/python3

if ! "$PY" -c 'import sys' >/dev/null 2>&1; then
  echo "Python 3 fehlt – bitte im Terminal 'xcode-select --install' ausführen." >>"$LOG"
  exit 1
fi

NOTIFY=""
if [ "$1" = "--scheduled" ]; then
  NOTIFY="--notify"
else
  mkdir -p "$HOME/Library/LaunchAgents"
  DAYS=""
  for d in 1 2 3 4 5; do
    DAYS="$DAYS<dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>0</integer></dict>"
  done
  APPBIN_ABS="$(cd "$(dirname "$APPBIN")" && pwd)/NewsMomentum"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$APPBIN_ABS</string><string>--scheduled</string></array>
  <key>StartCalendarInterval</key><array>$DAYS</array>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
EOF
  launchctl unload "$PLIST" >/dev/null 2>&1
  launchctl load "$PLIST"
fi

exec "$PY" "$SCRIPT" --no-open $NOTIFY 2>>"$LOG"

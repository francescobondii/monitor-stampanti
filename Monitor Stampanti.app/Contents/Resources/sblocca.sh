#!/bin/bash
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
# Rende visibili a questo Mac nome documento, utente e computer dei lavori
# arrivati dagli altri computer (CUPS normalmente li nasconde).
# Fa una copia di sicurezza di cupsd.conf e la ripristina se qualcosa va storto.
CONF="${CUPSD_CONF:-/etc/cups/cupsd.conf}"
COPIA="$CONF.prima-di-monitor-stampanti"
[ -f "$COPIA" ] || cp -p "$CONF" "$COPIA" || exit 1
TMP="$(mktemp)"
awk '
  /^[[:space:]]*JobPrivateValues[[:space:]]/ && dentro { next }
  { print }
  /^<Policy[[:space:]]/ { print "  JobPrivateValues none"; dentro=1 }
  /^<\/Policy>/ { dentro=0 }
' "$CONF" > "$TMP"
# tiene in memoria fino a 2000 lavori completati invece di 500
grep -v -E '^[[:space:]]*MaxJobs[[:space:]]' "$TMP" > "$TMP.2" && echo "MaxJobs 2000" >> "$TMP.2"
cat "$TMP.2" > "$CONF"
rm -f "$TMP" "$TMP.2"
if command -v cupsd >/dev/null 2>&1 && ! cupsd -t -c "$CONF" >/dev/null 2>&1; then
  cp -p "$COPIA" "$CONF"
  echo "Configurazione non valida, ho rimesso quella di prima." >&2
  exit 1
fi
launchctl kickstart -k system/org.cups.cupsd 2>/dev/null || launchctl stop org.cups.cupsd 2>/dev/null || true
exit 0

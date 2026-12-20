#!/bin/bash
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
# Rimette la configurazione di stampa com'era prima di Monitor Stampanti.
CONF="${CUPSD_CONF:-/etc/cups/cupsd.conf}"
COPIA="$CONF.prima-di-monitor-stampanti"
if [ ! -f "$COPIA" ]; then echo "Non trovo la copia di sicurezza." >&2; exit 1; fi
cp -p "$COPIA" "$CONF" && rm -f "$COPIA"
launchctl kickstart -k system/org.cups.cupsd 2>/dev/null || launchctl stop org.cups.cupsd 2>/dev/null || true
exit 0

# -*- coding: utf-8 -*-
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
"""
Monitor Stampanti - icone delle stampanti e apertura di Stampanti e scanner.

- L'icona e' quella che macOS mostra nelle preferenze: PrinterIcon.icns dentro l'app della coda
  (~/Library/Printers/<nome>.app) oppure il file indicato nel PPD (*APPrinterIconPath).
  Viene convertita in PNG con sips e tenuta da parte.
- Le preferenze si aprono direttamente su Stampanti e scanner, con la stampante selezionata e la
  finestra Opzioni e forniture aperta (serve il permesso di Accessibilita' la prima volta).
"""
from __future__ import print_function

import os
import re
import subprocess

CARTELLA_CODE = os.path.expanduser("~/Library/Printers")
PANNELLO = "x-apple.systempreferences:com.apple.preference.printfax"


def _testo(b):
    if isinstance(b, bytes):
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            return b.decode("latin-1")
    return b or u""


def norm(x):
    return re.sub(r"[^a-z0-9]", "", _testo(x).lower())


def app_della_coda(coda, nome):
    """Percorso dell'app della coda in ~/Library/Printers, o None."""
    try:
        candidati = [f[:-4] for f in os.listdir(CARTELLA_CODE) if f.endswith(".app")]
    except OSError:
        return None
    for c in candidati:
        if norm(c) in (norm(nome), norm(coda)):
            return os.path.join(CARTELLA_CODE, c + ".app")
    for c in candidati:
        if norm(nome) and (norm(nome) in norm(c) or norm(c) in norm(nome)):
            return os.path.join(CARTELLA_CODE, c + ".app")
    return None


def _icona_originale(coda, nome):
    app = app_della_coda(coda, nome)
    if app:
        for f in ("PrinterIcon.icns", "PrinterIcon.png"):
            p = os.path.join(app, "Contents", "Resources", f)
            if os.path.exists(p):
                return p
    for ppd in ("/etc/cups/ppd/%s.ppd" % coda, "/private/etc/cups/ppd/%s.ppd" % coda):
        try:
            with open(ppd, "rb") as fh:
                for riga in fh:
                    m = re.match(br'\*APPrinterIconPath:\s*"([^"]+)"', riga)
                    if m:
                        p = _testo(m.group(1))
                        if os.path.exists(p):
                            return p
        except (IOError, OSError):
            continue
    return None


def icona_png(coda, nome, cartella_cache):
    """PNG dell'icona della stampante (256 px), convertito una volta e poi riletto dalla cache."""
    orig = _icona_originale(coda, nome)
    if not orig:
        return None
    if orig.endswith(".png"):
        return orig
    if not os.path.isdir(cartella_cache):
        try:
            os.makedirs(cartella_cache)
        except OSError:
            return None
    dest = os.path.join(cartella_cache, re.sub(r"[^A-Za-z0-9_.-]", "_", coda) + ".png")
    try:
        if os.path.exists(dest) and os.path.getmtime(dest) >= os.path.getmtime(orig):
            return dest
        with open(os.devnull, "w") as nulla:
            subprocess.call(["sips", "-s", "format", "png", "-Z", "256", orig, "--out", dest],
                            stdout=nulla, stderr=nulla)
        return dest if os.path.exists(dest) else None
    except OSError:
        return None


# AppleScript: apre Stampanti e scanner, seleziona la stampante per nome e preme "Opzioni e forniture".
# Cerca le etichette nel contenuto della finestra, quindi funziona in italiano e in inglese.
SCRIPT = u'''
on run argv
  set nomeSt to item 1 of argv
  tell application "System Preferences"
    activate
    set current pane to pane id "com.apple.preference.printfax"
  end tell
  tell application "System Events"
    tell process "System Preferences"
      repeat 50 times
        if exists window 1 then exit repeat
        delay 0.1
      end repeat
      delay 0.8
      set w to window 1
      set selezionata to false
      repeat with el in (entire contents of w)
        try
          if role of el is "AXStaticText" and value of el is nomeSt then
            set p to el
            repeat 6 times
              set p to value of attribute "AXParent" of p
              if role of p is "AXRow" then
                set value of attribute "AXSelected" of p to true
                set selezionata to true
                exit repeat
              end if
            end repeat
          end if
        end try
        if selezionata then exit repeat
      end repeat
      if not selezionata then return "pannello"
      delay 0.5
      repeat with el in (entire contents of w)
        try
          if role of el is "AXButton" then
            set n to name of el
            if n starts with "Opzioni" or n starts with "Options" then
              click el
              return "opzioni"
            end if
          end if
        end try
      end repeat
      return "selezionata"
    end tell
  end tell
end run
'''


def apri_preferenze(nome, con_opzioni=True):
    """Ritorna: 'opzioni' (finestra delle caratteristiche aperta), 'selezionata', 'pannello' o 'permesso'."""
    if not con_opzioni or not nome:
        subprocess.call(["open", PANNELLO])
        return "pannello"
    try:
        p = subprocess.Popen(["osascript", "-", nome], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err = p.communicate(SCRIPT.encode("utf-8"))
    except OSError:
        subprocess.call(["open", PANNELLO])
        return "pannello"
    out, err = _testo(out).strip(), _testo(err)
    if p.returncode != 0:
        # -1719 / -25211: l'app non ha il permesso di Accessibilita'
        subprocess.call(["open", PANNELLO])
        if "1719" in err or "25211" in err or "assistive" in err.lower() or "accessibilit" in err.lower():
            return "permesso"
        return "pannello"
    return out or "pannello"


def apri_permesso_accessibilita():
    subprocess.call(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"])

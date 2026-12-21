# -*- coding: utf-8 -*-
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
"""
Monitor Stampanti - lingua del programma (italiano, inglese, spagnolo).

I testi sono scritti in italiano nel codice; lingue.json contiene per ogni
testo la versione inglese e spagnola. La pagina usa lo stesso file.
"""
from __future__ import print_function

import io
import json
import os
import re
import subprocess

LINGUE = ("it", "en", "es")
QUI = os.path.dirname(os.path.abspath(__file__))
_TESTI = {}
_attiva = ["it"]


def _carica():
    if not _TESTI:
        try:
            with io.open(os.path.join(QUI, "lingue.json"), encoding="utf-8") as f:
                _TESTI.update(json.load(f))
        except Exception:
            pass
    return _TESTI


def lingua_di_sistema():
    """Prima lingua scelta in Preferenze di Sistema > Lingua e zona, ridotta a it/en/es."""
    try:
        out = subprocess.check_output(["defaults", "read", "-g", "AppleLanguages"],
                                      stderr=open(os.devnull, "w"))
        out = out.decode("utf-8", "replace") if isinstance(out, bytes) else out
        for codice in re.findall(r'"?([A-Za-z]{2,3})[-_A-Za-z]*"?', out):
            codice = codice.lower()
            if codice in LINGUE:
                return codice
            return "en"
    except Exception:
        pass
    env = (os.environ.get("LANG") or "")[:2].lower()
    return env if env in LINGUE else "en"


def imposta(scelta):
    """scelta: 'auto', 'it', 'en' o 'es'. Restituisce la lingua attiva."""
    _attiva[0] = scelta if scelta in LINGUE else lingua_di_sistema()
    return _attiva[0]


def attiva():
    return _attiva[0]


def t(testo):
    """Traduce un testo italiano nella lingua attiva; se manca resta com'e'."""
    if _attiva[0] == "it" or not testo:
        return testo
    return _carica().get(_attiva[0], {}).get(testo, testo)


def n(uno, molti, quanti):
    """Singolare o plurale tradotto, con il numero al posto di %d."""
    return t(uno if quanti == 1 else molti) % quanti

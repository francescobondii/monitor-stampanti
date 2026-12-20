# -*- coding: utf-8 -*-
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
"""Firme degli aggiornamenti.

Firme Ed25519 (RFC 8032) scritte in Python puro, compatibili con Python 2.7 e 3:
il programma controlla che ogni aggiornamento scaricato venga
davvero da Francesco Bondi. La chiave privata non sta mai nel programma.
"""
from __future__ import print_function

import base64
import binascii
import hashlib
import json

# Chiave pubblica di Francesco Bondi (solo per verificare, non permette di firmare)
CHIAVE_PUBBLICA = "jTVBLTR3-_elcCCnrfLlKmbwxa0N8eZC6D4eFvhEwMI"

# ---------------------------------------------------------------- Ed25519

_q = 2 ** 255 - 19
_l = 2 ** 252 + 27742317777372353535851937790883648493


def _inv(x):
    return pow(x, _q - 2, _q)


_d = (-121665 * _inv(121666)) % _q
_I = pow(2, (_q - 1) // 4, _q)


def _xrecover(y):
    xx = (y * y - 1) * _inv(_d * y * y + 1)
    x = pow(xx, (_q + 3) // 8, _q)
    if (x * x - xx) % _q != 0:
        x = (x * _I) % _q
    if x % 2 != 0:
        x = _q - x
    return x


_By = (4 * _inv(5)) % _q
_Bx = _xrecover(_By)
_B = (_Bx, _By, 1, (_Bx * _By) % _q)
_ZERO = (0, 1, 1, 0)


def _somma(P, Q):
    x1, y1, z1, t1 = P
    x2, y2, z2, t2 = Q
    a = (y1 - x1) * (y2 - x2) % _q
    b = (y1 + x1) * (y2 + x2) % _q
    c = t1 * 2 * _d * t2 % _q
    dd = z1 * 2 * z2 % _q
    e, f, g, h = b - a, dd - c, dd + c, b + a
    return (e * f % _q, g * h % _q, f * g % _q, e * h % _q)


def _per(P, n):
    R = _ZERO
    while n > 0:
        if n & 1:
            R = _somma(R, P)
        P = _somma(P, P)
        n >>= 1
    return R


def _bytes(b):
    return bytearray(b)


def _int_le(b):
    return int(binascii.hexlify(bytes(bytearray(b)[::-1])), 16) if len(b) else 0


def _le_bytes(n, lung):
    h = "%0*x" % (lung * 2, n)
    return bytes(bytearray(binascii.unhexlify(h))[::-1])


def _codifica(P):
    x, y, z, _t = P
    zi = _inv(z)
    x, y = x * zi % _q, y * zi % _q
    return _le_bytes(y | ((x & 1) << 255), 32)


def _decodifica(s):
    n = _int_le(s)
    y = n & ((1 << 255) - 1)
    if y >= _q:
        raise ValueError("punto non valido")
    x = _xrecover(y)
    if (x & 1) != (n >> 255):
        x = _q - x
    P = (x, y, 1, x * y % _q)
    if (-x * x + y * y - 1 - _d * x * x * y * y) % _q != 0:
        raise ValueError("punto fuori curva")
    return P


def _h(*parti):
    m = hashlib.sha512()
    for p in parti:
        m.update(p)
    return _int_le(m.digest())


def chiave_pubblica_da_seme(seme):
    h = hashlib.sha512(seme).digest()
    a = 2 ** 254 | (_int_le(h[:32]) & ((1 << 254) - 8))
    return _codifica(_per(_B, a))


def firma(seme, messaggio):
    """Firma con il seme privato di 32 byte. Serve solo agli strumenti di Francesco."""
    h = hashlib.sha512(seme).digest()
    a = 2 ** 254 | (_int_le(h[:32]) & ((1 << 254) - 8))
    pk = _codifica(_per(_B, a))
    r = _h(h[32:64], messaggio) % _l
    R = _codifica(_per(_B, r))
    S = (r + _h(R, pk, messaggio) * a) % _l
    return R + _le_bytes(S, 32)


def verifica(chiave, firma_b, messaggio):
    try:
        if len(chiave) != 32 or len(firma_b) != 64:
            return False
        A = _decodifica(chiave)
        R = _decodifica(firma_b[:32])
        S = _int_le(firma_b[32:])
        if S >= _l:
            return False
        k = _h(firma_b[:32], chiave, messaggio) % _l
        return _codifica(_per(_B, S)) == _codifica(_somma(R, _per(A, k)))
    except Exception:
        return False


# ---------------------------------------------------------------- base64 senza "="

def b64(b):
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def unb64(s):
    s = str(s).strip()
    return base64.urlsafe_b64decode((s + "=" * (-len(s) % 4)).encode("ascii"))


def _pubblica():
    return unb64(CHIAVE_PUBBLICA)


# ---------------------------------------------------------------- manifesto degli aggiornamenti

def hash_file(percorso):
    h = hashlib.sha256()
    with open(percorso, "rb") as f:
        for blocco in iter(lambda: f.read(65536), b""):
            h.update(blocco)
    return h.hexdigest()


def verifica_manifesto(testo, firma_txt):
    """Controlla la firma del manifesto (testo in byte). Restituisce il dizionario o None."""
    try:
        if not verifica(_pubblica(), unb64(firma_txt), testo):
            return None
        return json.loads(testo.decode("utf-8"))
    except Exception:
        return None

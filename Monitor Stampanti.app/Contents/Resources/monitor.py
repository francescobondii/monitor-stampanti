# -*- coding: utf-8 -*-
"""
Monitor Stampanti
Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.

Legge livelli di inchiostro/toner, forniture, vassoi
e code di stampa di tutte le stampanti aggiunte al Mac (USB e di rete).

Funziona con il Python 2.7 di sistema di macOS 10.13-10.15 e con Python 3.
Non usa librerie esterne: parla IPP con CUPS e con le stampanti, e SNMP
(Printer-MIB) con le stampanti di rete che non rispondono via IPP.
"""
from __future__ import print_function

import json
import os
import random
import re
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time

PY2 = sys.version_info[0] == 2
if PY2:
    import httplib as http_client
    import urlparse
    from urllib import unquote
    from BaseHTTPServer import HTTPServer, BaseHTTPRequestHandler
    from SocketServer import ThreadingMixIn
    text_type = unicode  # noqa: F821
else:
    import http.client as http_client
    import urllib.parse as urlparse
    from urllib.parse import unquote
    from http.server import HTTPServer, BaseHTTPRequestHandler
    from socketserver import ThreadingMixIn
    text_type = str

PORTA = 47631
PORTA_RETE = 47632
VERSIONE = "4.7.0"
FIRMA = "monitor-stampanti-4.7"
COPYRIGHT = u"\u00a9 2026 Francesco Bondi \u00b7 Ricordi Appesi, Faenza. Licenza MIT."
TIMEOUT_RETE = 4.0
INTERVALLO = 20  # secondi tra un aggiornamento automatico e l'altro


def to_bytes(s):
    if isinstance(s, bytes):
        return s
    return s.encode("utf-8")


def to_text(b):
    if isinstance(b, text_type):
        return b
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1")


def _msg(e):
    try:
        return to_text(str(e))
    except Exception:
        return e.__class__.__name__


# ---------------------------------------------------------------- IPP

TAG_OP, TAG_JOB, TAG_END, TAG_PRINTER = 0x01, 0x02, 0x03, 0x04
T_INT, T_BOOL, T_ENUM = 0x21, 0x22, 0x23
T_OCTET, T_DATE, T_RES, T_RANGE = 0x30, 0x31, 0x32, 0x33
T_BEGCOL, T_TEXTLANG, T_NAMELANG, T_ENDCOL = 0x34, 0x35, 0x36, 0x37
T_TEXT, T_NAME, T_KEYWORD, T_URI = 0x41, 0x42, 0x44, 0x45
T_CHARSET, T_LANG, T_MEMBER = 0x47, 0x48, 0x4A

OP_GET_PRINTER_ATTR = 0x000B
OP_GET_JOBS = 0x000A
OP_CUPS_GET_PRINTERS = 0x4002

ATTR_STAMPANTE = [
    "printer-name", "printer-info", "printer-location", "printer-make-and-model",
    "device-uri", "printer-uri-supported", "printer-state", "printer-state-reasons",
    "printer-state-message", "printer-is-shared", "printer-type", "queued-job-count",
    "marker-names", "marker-levels", "marker-colors", "marker-types",
    "marker-low-levels", "marker-high-levels", "marker-message",
    "printer-supply", "printer-supply-description", "printer-input-tray",
    "media-ready", "printer-alert", "printer-alert-description",
    "printer-firmware-string-version", "printer-uuid", "printer-more-info",
    "printer-state-change-time",
]

ATTR_LAVORO = [
    "job-id", "job-name", "job-originating-user-name", "job-originating-host-name",
    "job-state", "job-state-reasons", "job-printer-uri", "time-at-creation",
    "time-at-processing", "time-at-completed", "date-time-at-creation",
    "date-time-at-completed", "job-k-octets", "job-impressions",
    "job-impressions-completed", "job-media-sheets-completed", "copies",
]


def _utente():
    try:
        import getpass
        return getpass.getuser()
    except Exception:
        return os.environ.get("USER", "monitor")


def _attr(tag, nome, valore):
    nome = to_bytes(nome)
    if isinstance(valore, bool):
        v = struct.pack(">B", 1 if valore else 0)
    elif isinstance(valore, int):
        v = struct.pack(">i", valore)
    else:
        v = to_bytes(valore)
    return struct.pack(">BH", tag, len(nome)) + nome + struct.pack(">H", len(v)) + v


def ipp_richiesta(op, uri=None, extra=None, attrs=None):
    corpo = struct.pack(">BBHI", 2, 0, op, random.randint(1, 2 ** 30))
    corpo += struct.pack(">B", TAG_OP)
    corpo += _attr(T_CHARSET, "attributes-charset", "utf-8")
    corpo += _attr(T_LANG, "attributes-natural-language", "en")
    if uri:
        corpo += _attr(T_URI, "printer-uri", uri)
    corpo += _attr(T_NAME, "requesting-user-name", _utente())
    for tag, nome, valore in (extra or []):
        corpo += _attr(tag, nome, valore)
    if attrs:
        corpo += _attr(T_KEYWORD, "requested-attributes", attrs[0])
        for a in attrs[1:]:
            corpo += _attr(T_KEYWORD, "", a)
    corpo += struct.pack(">B", TAG_END)
    return corpo


def _valore(tag, v):
    if 0x10 <= tag <= 0x1F:
        return None
    if tag in (T_INT, T_ENUM) and len(v) == 4:
        return struct.unpack(">i", v)[0]
    if tag == T_BOOL and len(v) == 1:
        return bool(struct.unpack(">B", v)[0])
    if tag == T_RANGE and len(v) == 8:
        return list(struct.unpack(">ii", v))
    if tag == T_RES and len(v) == 9:
        return list(struct.unpack(">iiB", v))
    if tag == T_DATE and len(v) == 11:
        a, me, g, o, mi, s, ds, segno, oz, mz = struct.unpack(">HBBBBBBcBB", v)
        off = (oz * 3600 + mz * 60) * (-1 if segno == b"-" else 1)
        try:
            import calendar
            return calendar.timegm((a, me, g, o, mi, s, 0, 0, 0)) - off
        except Exception:
            return None
    if tag in (T_TEXTLANG, T_NAMELANG) and len(v) >= 4:
        ll = struct.unpack(">H", v[:2])[0]
        tl = struct.unpack(">H", v[2 + ll:4 + ll])[0]
        return to_text(v[4 + ll:4 + ll + tl])
    if tag == T_OCTET or 0x40 <= tag <= 0x4F:
        return to_text(v).replace(u"\x00", u"")
    return None


def ipp_decodifica(dati):
    """Restituisce (status, [gruppi]) dove ogni gruppo e' (tag, {nome: [valori]})."""
    if len(dati) < 8:
        raise ValueError("risposta IPP troppo corta")
    status = struct.unpack(">H", dati[2:4])[0]
    pos = 8
    gruppi = []
    corrente = None
    ultimo = None
    pila = []  # per le collection annidate: (dict, nome_membro)

    def leggi(p):
        tag = struct.unpack(">B", dati[p:p + 1])[0]
        p += 1
        ln = struct.unpack(">H", dati[p:p + 2])[0]
        p += 2
        nome = to_text(dati[p:p + ln])
        p += ln
        lv = struct.unpack(">H", dati[p:p + 2])[0]
        p += 2
        v = dati[p:p + lv]
        return tag, nome, v, p + lv

    while pos < len(dati):
        tag = struct.unpack(">B", dati[pos:pos + 1])[0]
        if tag == TAG_END:
            break
        if tag < 0x10:
            corrente = {}
            gruppi.append((tag, corrente))
            pos += 1
            continue
        tag, nome, v, pos = leggi(pos)
        if corrente is None:
            continue
        if pila:
            col, membro = pila[-1]
            if tag == T_MEMBER:
                pila[-1] = (col, to_text(v))
            elif tag == T_ENDCOL:
                pila.pop()
            elif tag == T_BEGCOL:
                nuova = {}
                col.setdefault(membro, []).append(nuova)
                pila.append((nuova, None))
            elif membro:
                col.setdefault(membro, []).append(_valore(tag, v))
            continue
        if tag == T_BEGCOL:
            nuova = {}
            if nome:
                ultimo = nome
                corrente[nome] = [nuova]
            elif ultimo:
                corrente.setdefault(ultimo, []).append(nuova)
            pila.append((nuova, None))
            continue
        if nome:
            ultimo = nome
            corrente[nome] = [_valore(tag, v)]
        elif ultimo:
            corrente.setdefault(ultimo, []).append(_valore(tag, v))
    return status, gruppi


def ipp_invia(url, corpo, timeout=TIMEOUT_RETE):
    """url: ipp://, ipps://, http:// o https://. Ritorna i byte della risposta."""
    u = urlparse.urlparse(url)
    schema = u.scheme.lower()
    host = u.hostname
    sicuro = schema in ("ipps", "https")
    porta = u.port or (443 if schema == "https" else 631)
    percorso = u.path or "/"
    if sicuro:
        try:
            ctx = ssl._create_unverified_context()
        except AttributeError:
            ctx = None
        if ctx is not None:
            conn = http_client.HTTPSConnection(host, porta, timeout=timeout, context=ctx)
        else:
            conn = http_client.HTTPSConnection(host, porta, timeout=timeout)
    else:
        conn = http_client.HTTPConnection(host, porta, timeout=timeout)
    try:
        conn.request("POST", percorso, corpo, {"Content-Type": "application/ipp"})
        r = conn.getresponse()
        dati = r.read()
        if r.status != 200:
            raise IOError("HTTP %d" % r.status)
        return dati
    finally:
        conn.close()


def gruppi_di(gruppi, tag):
    return [g for t, g in gruppi if t == tag]


def primo(d, k, default=None):
    v = d.get(k)
    if not v:
        return default
    return v[0]


# ---------------------------------------------------------------- SNMP

def _ber_len(n):
    if n < 0x80:
        return struct.pack(">B", n)
    s = b""
    while n:
        s = struct.pack(">B", n & 0xFF) + s
        n >>= 8
    return struct.pack(">B", 0x80 | len(s)) + s


def _ber(tag, contenuto):
    return struct.pack(">B", tag) + _ber_len(len(contenuto)) + contenuto


def _ber_int(n):
    s = b""
    while True:
        s = struct.pack(">B", n & 0xFF) + s
        n >>= 8
        if (n == 0 and not (struct.unpack(">B", s[:1])[0] & 0x80)) or \
           (n == -1 and (struct.unpack(">B", s[:1])[0] & 0x80)):
            break
    return _ber(0x02, s)


def _oid_enc(oid):
    p = [int(x) for x in oid.strip(".").split(".")]
    out = struct.pack(">B", p[0] * 40 + p[1])
    for n in p[2:]:
        parti = [n & 0x7F]
        n >>= 7
        while n:
            parti.insert(0, (n & 0x7F) | 0x80)
            n >>= 7
        out += struct.pack(">%dB" % len(parti), *parti)
    return _ber(0x06, out)


def _oid_dec(b):
    by = bytearray(b)
    if not by:
        return ""
    p = [by[0] // 40, by[0] % 40]
    n = 0
    for c in by[1:]:
        n = (n << 7) | (c & 0x7F)
        if not c & 0x80:
            p.append(n)
            n = 0
    return ".".join(str(x) for x in p)


def _ber_leggi(b, pos):
    by = bytearray(b)
    tag = by[pos]
    pos += 1
    ln = by[pos]
    pos += 1
    if ln & 0x80:
        k = ln & 0x7F
        ln = 0
        for _ in range(k):
            ln = (ln << 8) | by[pos]
            pos += 1
    return tag, b[pos:pos + ln], pos + ln


def _snmp_valore(tag, v):
    by = bytearray(v)
    if tag == 0x02 or tag in (0x41, 0x42, 0x43, 0x46):
        n = 0
        for c in by:
            n = (n << 8) | c
        if tag == 0x02 and by and by[0] & 0x80:
            n -= 1 << (8 * len(by))
        return n
    if tag == 0x04:
        return to_text(v).replace(u"\x00", u"").strip()
    if tag == 0x06:
        return _oid_dec(v)
    return None


def snmp_richiesta(host, oid, versione, community="public", timeout=1.5):
    rid = random.randint(1, 2 ** 30)
    vb = _ber(0x30, _ber(0x30, _oid_enc(oid) + b"\x05\x00"))
    if versione == 1:  # v2c GETBULK
        pdu = _ber(0xA5, _ber_int(rid) + _ber_int(0) + _ber_int(25) + vb)
    else:  # v1 GETNEXT
        pdu = _ber(0xA1, _ber_int(rid) + _ber_int(0) + _ber_int(0) + vb)
    msg = _ber(0x30, _ber_int(versione) + _ber(0x04, to_bytes(community)) + pdu)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(msg, (host, 161))
        dati = s.recvfrom(65535)[0]
    finally:
        s.close()
    _, seq, _ = _ber_leggi(dati, 0)
    _, _, p = _ber_leggi(seq, 0)      # versione
    _, _, p = _ber_leggi(seq, p)      # community
    _, pdu, _ = _ber_leggi(seq, p)
    _, _, p = _ber_leggi(pdu, 0)      # request id
    _, err, p = _ber_leggi(pdu, p)
    _, _, p = _ber_leggi(pdu, p)
    _, vbl, _ = _ber_leggi(pdu, p)
    if _snmp_valore(0x02, err):
        return []
    out = []
    q = 0
    while q < len(vbl):
        _, vbx, q = _ber_leggi(vbl, q)
        _, o, r = _ber_leggi(vbx, 0)
        t, v, _ = _ber_leggi(vbx, r)
        if t in (0x80, 0x81, 0x82):
            out.append((_oid_dec(o), None, True))
        else:
            out.append((_oid_dec(o), _snmp_valore(t, v), False))
    return out


def snmp_walk(host, radice, versione, limite=400):
    risultati = {}
    corrente = radice
    for _ in range(limite):
        righe = snmp_richiesta(host, corrente, versione)
        if not righe:
            break
        fine = False
        for oid, val, stop in righe:
            if stop or not (oid + ".").startswith(radice + "."):
                fine = True
                break
            risultati[oid] = val
            corrente = oid
        if fine:
            break
    return risultati


def _tabella(dati, radice):
    """Da {oid: valore} a {indice: {colonna: valore}}."""
    t = {}
    for oid, v in dati.items():
        resto = oid[len(radice) + 1:].split(".")
        if len(resto) < 2:
            continue
        col = int(resto[0])
        idx = ".".join(resto[1:])
        t.setdefault(idx, {})[col] = v
    return t


TIPI_FORNITURA = {
    3: "toner", 4: "toner di scarto", 5: "inchiostro", 6: "cartuccia d'inchiostro",
    7: "nastro d'inchiostro", 8: "inchiostro di scarto", 9: "fotoconduttore",
    10: "developer", 11: "olio fusore", 12: "cera", 13: "cera di scarto",
    14: "fusore", 15: "corona", 16: "olio fusore", 17: "pulitore",
    19: "pulitore fusore", 20: "cartuccia toner", 21: "nastro",
    22: "nastro di scarto", 23: "nastro", 24: "vaschetta di recupero",
    32: "tamburo", 33: "kit di manutenzione",
}


def snmp_stampante(host):
    base = "1.3.6.1.2.1.43"
    versione = 1
    try:
        forn = snmp_walk(host, base + ".11.1.1", 1)
    except Exception:
        forn = {}
    if not forn:
        versione = 0
        forn = snmp_walk(host, base + ".11.1.1", 0)
    if not forn:
        return None
    colori = _tabella(snmp_walk(host, base + ".12.1.1", versione), base + ".12.1.1")
    tab = _tabella(forn, base + ".11.1.1")
    forniture = []
    for idx in sorted(tab, key=lambda x: [int(p) for p in x.split(".")]):
        r = tab[idx]
        nome = r.get(6) or TIPI_FORNITURA.get(r.get(5), "fornitura")
        livello, massimo = r.get(9), r.get(8)
        colore = None
        ci = r.get(3)
        if ci:
            dev = idx.split(".")[0]
            colore = (colori.get("%s.%s" % (dev, ci)) or {}).get(4)
        forniture.append(_fornitura(nome, livello, massimo, colore,
                                    TIPI_FORNITURA.get(r.get(5)) or ("inchiostro" if colore else "altro"),
                                    consumabile=(r.get(4) != 4 and r.get(5) not in (4, 8, 13, 22, 24))))
    vassoi = []
    inp = _tabella(snmp_walk(host, base + ".8.2.1", versione), base + ".8.2.1")
    for idx in sorted(inp):
        r = inp[idx]
        vassoi.append(_vassoio(r.get(13) or r.get(18) or ("Vassoio " + idx.split(".")[-1]),
                               r.get(10), r.get(9), r.get(12)))
    contatore = None
    vita = snmp_walk(host, base + ".10.2.1.4", versione)
    if vita:
        contatore = sum(v for v in vita.values() if isinstance(v, int) and v > 0) or None
    return {"forniture": forniture, "vassoi": vassoi, "pagine_totali": contatore}


# ---------------------------------------------------------------- normalizzazione

def _percentuale(livello, massimo):
    if livello is None:
        return None, "sconosciuto"
    if livello == -3:
        return None, "presente"
    if livello < 0:
        return None, "sconosciuto"
    if massimo and massimo > 0:
        return max(0, min(100, int(round(100.0 * livello / massimo)))), None
    if massimo in (-2, -1, None) and 0 <= livello <= 100:
        return livello, None
    return None, "sconosciuto"


NOMI_COLORI = {
    "black": "#1d1d1f", "nero": "#1d1d1f", "cyan": "#00a0e3", "ciano": "#00a0e3",
    "magenta": "#e4007c", "yellow": "#f6d300", "giallo": "#f6d300",
    "light cyan": "#7fd3f0", "light magenta": "#f290c4", "photo black": "#333336",
    "matte black": "#2a2a2a", "gray": "#8e8e93", "grey": "#8e8e93",
    "light gray": "#c7c7cc", "red": "#e0322b", "blue": "#2251c4", "green": "#2aa84a",
}


def _colore(c, nome=""):
    if c and isinstance(c, text_type) and c.startswith("#"):
        return c[:7]
    chiave = (c or "").lower().strip()
    if chiave in NOMI_COLORI:
        return NOMI_COLORI[chiave]
    n = (nome or "").lower()
    for k in ("light cyan", "light magenta", "photo black", "matte black",
              "black", "cyan", "magenta", "yellow", "nero", "ciano", "giallo"):
        if k in n:
            return NOMI_COLORI[k]
    return "#8e8e93"


def _gruppo(tipo, consumabile):
    t = (tipo or "").lower().replace("-", "").replace(" ", "")
    if not consumabile or t.startswith("waste") or "scarto" in t or "recupero" in t:
        return "recupero"
    for k in ("toner", "ink", "inchiostro", "ribbon", "nastro", "wax", "cera"):
        if k in t:
            return "inchiostro"
    return "altro" if t else "inchiostro"


def _fornitura(nome, livello, massimo, colore, tipo=None, consumabile=True):
    perc, stato = _percentuale(livello, massimo)
    gruppo = _gruppo(tipo, consumabile)
    return {"nome": nome, "percentuale": perc, "nota": stato,
            "colore": _colore(colore, nome) if gruppo == "inchiostro" else "#8e8e93",
            "tipo": tipo, "consumabile": gruppo != "recupero", "gruppo": gruppo}


def _vassoio(nome, livello, massimo, carta):
    perc, stato = _percentuale(livello, massimo)
    if livello == -3:
        stato = "carta presente"
    elif livello == 0:
        perc, stato = 0, "vuoto"
    return {"nome": nome, "percentuale": perc, "nota": stato, "carta": carta}


def _kv(s):
    out = {}
    for parte in (s or "").split(";"):
        if "=" in parte:
            k, v = parte.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _int(x, default=None):
    try:
        return int(x)
    except (TypeError, ValueError):
        return default


def forniture_da_ipp(a):
    out = []
    supply = a.get("printer-supply") or []
    descr = a.get("printer-supply-description") or []
    for i, s in enumerate(supply):
        if not s:
            continue
        kv = _kv(s)
        nome = descr[i] if i < len(descr) and descr[i] else (kv.get("colorantname") or kv.get("type") or "fornitura")
        out.append(_fornitura(nome, _int(kv.get("level")), _int(kv.get("maxcapacity")),
                              kv.get("colorantname"), kv.get("type"),
                              consumabile=(kv.get("class") != "receptacleThatIsFilled")))
    if out:
        return out
    nomi = a.get("marker-names") or []
    livelli = a.get("marker-levels") or []
    colori = a.get("marker-colors") or []
    tipi = a.get("marker-types") or []
    for i, nome in enumerate(nomi):
        lv = livelli[i] if i < len(livelli) else None
        col = colori[i] if i < len(colori) else None
        tipo = tipi[i] if i < len(tipi) else None
        out.append(_fornitura(nome or "fornitura", lv, 100, col, tipo,
                              consumabile=(tipo not in ("waste-ink", "waste-toner", "waste-water", "waste-wax"))))
    return out


def vassoi_da_ipp(a):
    out = []
    for s in a.get("printer-input-tray") or []:
        kv = _kv(s)
        if kv.get("type") == "other" and not kv.get("name"):
            continue
        out.append(_vassoio(kv.get("name") or "Vassoio", _int(kv.get("level")),
                            _int(kv.get("maxcapacity")), kv.get("medianame")))
    return out


STATI_STAMPANTE = {3: "pronta", 4: "sta stampando", 5: "ferma"}
STATI_LAVORO = {3: "in attesa", 4: "trattenuto", 5: "in stampa", 6: "fermo",
                7: "annullato", 8: "interrotto", 9: "completato"}

MOTIVI = {
    "media-empty": "carta finita", "media-needed": "serve carta",
    "media-low": "carta quasi finita", "media-jam": "carta inceppata",
    "toner-low": "toner quasi finito", "toner-empty": "toner finito",
    "marker-supply-low": "inchiostro quasi finito",
    "marker-supply-empty": "inchiostro finito",
    "marker-waste-almost-full": "vaschetta di recupero quasi piena",
    "marker-waste-full": "vaschetta di recupero piena",
    "cover-open": "coperchio aperto", "door-open": "sportello aperto",
    "offline-report": "non raggiungibile", "offline": "non raggiungibile",
    "paused": "in pausa", "shutdown": "spenta", "connecting-to-device": "connessione in corso",
    "other": "altro problema", "input-tray-missing": "vassoio mancante",
    "output-area-full": "vassoio di uscita pieno", "spool-area-full": "memoria piena",
    "developer-low": "developer quasi finito", "opc-near-eol": "tamburo a fine vita",
    "fuser-over-temp": "fusore troppo caldo", "interlock-open": "sportello aperto",
    "cups-missing-filter": "manca il driver", "cups-insecure-filter": "driver non sicuro",
    "moving-to-paused": "sta andando in pausa", "timed-out": "non risponde",
    "processing-to-stop-point": "sta terminando",
    "printer-stopped": "stampante ferma", "printer-stopped-partly": "stampante in parte ferma",
    "job-hold-until-specified": "trattenuto", "job-canceled-by-user": "annullato dall'utente",
    "job-canceled-at-device": "annullato sulla stampante", "aborted-by-system": "interrotto dal sistema",
    "document-format-error": "formato del documento non valido", "job-data-insufficient": "dati incompleti",
    "resources-are-not-ready": "stampante non pronta", "account-limit-reached": "limite raggiunto",
}


def traduci_motivi(lista):
    out = []
    for m in lista or []:
        if not m or m == "none":
            continue
        base = re.sub(r"-(report|warning|error)$", "", m)
        gravita = "errore" if m.endswith("-error") else ("avviso" if m.endswith("-warning") else "")
        testo = MOTIVI.get(base) or MOTIVI.get(m) or base.replace("-", " ")
        out.append({"testo": testo, "codice": m, "gravita": gravita})
    return out


def lavori_da_gruppi(gruppi):
    out = []
    for j in gruppi_di(gruppi, TAG_JOB):
        crea = primo(j, "time-at-creation")
        fine = primo(j, "time-at-completed")
        if not crea or crea < 1000000000:
            crea = primo(j, "date-time-at-creation")
        if not fine or fine < 1000000000:
            fine = primo(j, "date-time-at-completed")
        stato = primo(j, "job-state")
        pagine = primo(j, "job-impressions-completed") or primo(j, "job-media-sheets-completed")
        uri = primo(j, "job-printer-uri") or ""
        out.append({
            "id": primo(j, "job-id"),
            "documento": primo(j, "job-name") or "(senza nome)",
            "utente": primo(j, "job-originating-user-name") or "",
            "computer": primo(j, "job-originating-host-name") or "",
            "stato": STATI_LAVORO.get(stato, str(stato)),
            "stato_codice": stato,
            "motivi": [m["testo"] for m in traduci_motivi(j.get("job-state-reasons"))
                       if m["codice"] not in ("job-completed-successfully", "job-incoming",
                                               "job-printing", "job-queued", "processing-to-stop-point")],
            "creato": crea,
            "finito": fine,
            "pagine": pagine,
            "pagine_totali": primo(j, "job-impressions"),
            "kb": primo(j, "job-k-octets"),
            "coda": uri.rstrip("/").split("/")[-1] if uri else "",
        })
    return out


# ---------------------------------------------------------------- CUPS locale

CUPS_URL = "http://localhost:631/"


def stampanti_cups():
    dati = ipp_invia(CUPS_URL, ipp_richiesta(OP_CUPS_GET_PRINTERS, attrs=ATTR_STAMPANTE), timeout=8)
    _, gruppi = ipp_decodifica(dati)
    return gruppi_di(gruppi, TAG_PRINTER)


_finiti = {"t": 0, "max_id": 0, "attivi_prima": set(), "lista": [], "firma": None}


def _chiedi_lavori(quali, limite, primo_id=None):
    extra = [(T_KEYWORD, "which-jobs", quali), (T_BOOL, "my-jobs", False), (T_INT, "limit", limite)]
    if primo_id:
        extra.append((T_INT, "first-job-id", int(primo_id)))   # estensione di CUPS: solo dai lavori nuovi in poi
    corpo = ipp_richiesta(OP_GET_JOBS, uri="ipp://localhost/", extra=extra, attrs=ATTR_LAVORO)
    _, gruppi = ipp_decodifica(ipp_invia(CUPS_URL, corpo, timeout=8))
    return lavori_da_gruppi(gruppi)


def lavori_cups(stampanti=None):
    """Lavori di CUPS. Quelli in corso a ogni giro (pochi e leggeri); quelli finiti tutti solo alla
    partenza, poi soltanto i piu' recenti quando un lavoro esce dalla coda o ogni 60 secondi.
    Prima si chiedevano fino a 2000 lavori ogni 2 secondi e CUPS restava sempre occupato."""
    attivi = _chiedi_lavori("not-completed", 500)
    ids = set(j["id"] for j in attivi if j.get("id"))
    usciti = _finiti["attivi_prima"] - ids
    adesso = time.time()
    # una stampa velocissima puo' finire fra due giri senza mai comparire fra quelle in corso:
    # se una stampante ha cambiato stato da sola, si chiedono comunque gli ultimi lavori finiti
    firma = None
    if stampanti:
        firma = tuple(sorted((primo_val(a, "printer-name", ""), primo_val(a, "printer-state-change-time", 0))
                             for a in stampanti))
    cambiata = firma is not None and _finiti["firma"] is not None and firma != _finiti["firma"]
    if firma is not None:
        _finiti["firma"] = firma
    if not _finiti["max_id"]:
        finiti = _chiedi_lavori("completed", 2000)
        _finiti["t"] = adesso
        _finiti["lista"] = finiti
    elif usciti or cambiata or adesso - _finiti["t"] > 60:
        da = min(list(usciti) + [max(1, _finiti["max_id"] - 20)])
        nuovi = _chiedi_lavori("completed", 200, da)
        _finiti["t"] = adesso
        per_id = dict((j["id"], j) for j in _finiti["lista"])
        for j in nuovi:
            per_id[j["id"]] = j
        _finiti["lista"] = sorted(per_id.values(), key=lambda j: j.get("id") or 0)[-300:]
    _finiti["attivi_prima"] = ids
    tutti = attivi + _finiti["lista"]
    for j in tutti:
        if j.get("id") and j["id"] > _finiti["max_id"]:
            _finiti["max_id"] = j["id"]
    return tutti


def nomi_locali():
    nomi = set(["", "localhost", "127.0.0.1", "::1", "localhost.localdomain"])
    try:
        h = socket.gethostname().lower()
        nomi.update([h, h.split(".")[0], h.split(".")[0] + ".local"])
        for info in socket.getaddrinfo(socket.gethostname(), None):
            nomi.add(info[4][0])
    except Exception:
        pass
    for chiave in ("ComputerName", "LocalHostName"):
        n = _cmd(["scutil", "--get", chiave], timeout=3).strip().lower()
        if n:
            nomi.update([n, n + ".local"])
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.0.2.1", 9))  # nessun pacchetto inviato: serve solo a leggere l'IP
        nomi.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    return nomi


_NOMI_LOCALI = {"t": 0, "v": set()}


def e_locale(host):
    if time.time() - _NOMI_LOCALI["t"] > 600:
        _NOMI_LOCALI["v"] = nomi_locali()
        _NOMI_LOCALI["t"] = time.time()
    return (host or "").lower().rstrip(".") in _NOMI_LOCALI["v"]


_nomi_ip = {}


def nome_computer(indirizzo):
    """Prova a trasformare l'indirizzo IP del computer in un nome (es. iMac-di-Giulia.local)."""
    if not re.match(r"^[0-9.]+$|^[0-9a-fA-F:]+:[0-9a-fA-F:.]*$", indirizzo or ""):
        return indirizzo
    if indirizzo not in _nomi_ip:
        try:
            _nomi_ip[indirizzo] = socket.gethostbyaddr(indirizzo)[0].rstrip(".")
        except Exception:
            _nomi_ip[indirizzo] = None
    n = _nomi_ip[indirizzo]
    return "%s (%s)" % (n.replace(".local", ""), indirizzo) if n else indirizzo


def classifica(lavori):
    """Segna ogni lavoro di CUPS come locale o arrivato da un altro computer."""
    io = _utente()
    for j in lavori:
        if j["computer"]:
            j["remoto"] = not e_locale(j["computer"])
            j["nascosto"] = False
            if j["remoto"]:
                j["computer"] = nome_computer(j["computer"])
        else:
            # CUPS nasconde utente e computer dei lavori altrui (JobPrivateValues):
            # se non sono miei, quasi sempre arrivano da un altro Mac.
            j["nascosto"] = not j["utente"] or j["documento"] == "(senza nome)"
            j["remoto"] = bool(j["nascosto"] or (j["utente"] and j["utente"] != io))
    return lavori



# ---------------------------------------------------------------- storico

def cartella_dati():
    base = os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Monitor Stampanti")
    if not os.path.isdir(base):
        try:
            os.makedirs(base)
        except OSError:
            pass
    return base


FILE_STORICO = os.path.join(cartella_dati(), "storico.json")
GIORNI_STORICO = 180
_lock_storico = threading.Lock()
_storico = {"dati": None, "scritto": None, "sporco": False, "t_scrittura": 0, "t_pulizia": 0}


def carica_storico():
    if _storico["dati"] is None:
        try:
            with open(FILE_STORICO, "rb") as f:
                _storico["dati"] = json.loads(to_text(f.read()))
        except Exception:
            _storico["dati"] = {}
    return _storico["dati"]


def chiave_lavoro(j):
    if j.get("fonte") == "stampante":
        return "%s:p:%s:%s" % (j.get("coda"), j.get("id"), j.get("documento"))
    return "%s:%s:%s" % (j.get("coda"), j.get("id"), j.get("creato") or "")


def aggiorna_storico(lavori):
    """Tiene un registro dei lavori anche dopo che CUPS o la stampante li hanno cancellati.
    Tocca solo i lavori cambiati e scrive il file al massimo ogni 30 secondi."""
    with _lock_storico:
        st = carica_storico()
        adesso = time.time()
        for j in lavori:
            if not j.get("id"):
                continue
            chiave = chiave_lavoro(j)
            vecchio = st.get(chiave) or {}
            nuovo = dict(vecchio)
            nuovo.update(j)
            # non perdere i dati gia' visti se ora sono nascosti
            for campo in ("documento", "utente", "computer"):
                if vecchio.get(campo) and (not j.get(campo) or j.get(campo) == "(senza nome)"):
                    nuovo[campo] = vecchio[campo]
            if vecchio.get("pagine") and not j.get("pagine"):
                nuovo["pagine"] = vecchio["pagine"]
            if not nuovo.get("creato"):
                nuovo["creato"] = vecchio.get("creato") or adesso
            if not nuovo.get("finito") and (nuovo.get("stato_codice") or 0) >= 7:
                nuovo["finito"] = vecchio.get("finito") or adesso
            if nuovo != vecchio:
                st[chiave] = nuovo
                _storico["sporco"] = True
        if adesso - _storico["t_pulizia"] > 3600:
            _storico["t_pulizia"] = adesso
            limite = adesso - GIORNI_STORICO * 86400
            vecchi = [k for k, v in st.items() if (v.get("creato") or adesso) < limite]
            for k in vecchi:
                del st[k]
            if vecchi:
                _storico["sporco"] = True
        if _storico["sporco"] and adesso - _storico["t_scrittura"] > 30:
            scrivi_storico()


def scrivi_storico():
    """Va chiamata con _lock_storico preso."""
    _storico["t_scrittura"] = time.time()
    _storico["sporco"] = False
    try:
        tmp = FILE_STORICO + ".tmp"
        with open(tmp, "wb") as f:
            f.write(to_bytes(json.dumps(_storico["dati"], separators=(",", ":"))))
        os.rename(tmp, FILE_STORICO)
    except Exception:
        pass


def salva_storico_se_serve():
    with _lock_storico:
        if _storico["sporco"]:
            scrivi_storico()


def storico_remoti():
    with _lock_storico:
        out = [dict(v) for v in carica_storico().values() if v.get("remoto")]
    out.sort(key=lambda j: -(j.get("creato") or 0))
    return out

# ---------------------------------------------------------------- sblocco nomi

def stato_privacy_cups():
    """True se CUPS mostra a tutti nomi, utenti e computer dei lavori."""
    try:
        with open("/etc/cups/cupsd.conf", "rb") as f:
            testo = to_text(f.read())
    except Exception:
        return None
    blocco = re.search(r"<Policy default>(.*?)</Policy>", testo, re.S)
    if not blocco:
        return None
    return re.search(r"^\s*JobPrivateValues\s+none\s*$", blocco.group(1), re.M | re.I) is not None


def esegui_come_admin(script):
    percorso = os.path.join(CARTELLA, script)
    args = ["osascript", "-e", "on run argv",
            "-e", 'do shell script "/bin/bash " & quoted form of (item 1 of argv) with administrator privileges',
            "-e", "end run", percorso]
    try:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, err = p.communicate()
        return p.returncode == 0, to_text(err or out or b"").strip()
    except OSError as e:
        return False, _msg(e)


def _cmd(args, timeout=8):
    try:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        return ""
    timer = threading.Timer(timeout, p.kill)
    timer.start()
    try:
        out = p.communicate()[0]
    finally:
        timer.cancel()
    return to_text(out or b"")


def stampanti_lpstat():
    """Ripiego se CUPS non risponde via IPP: elenco minimo da lpstat."""
    out = []
    for riga in _cmd(["lpstat", "-v"]).splitlines():
        m = re.match(r"^\S+ \S+ (\S+?):\s+(\S+)$", riga.strip()) or \
            re.match(r"^device for (\S+?):\s+(\S+)$", riga.strip())
        if m:
            out.append({"printer-name": [m.group(1)], "device-uri": [m.group(2)]})
    return out


# ---------------------------------------------------------------- stampanti di rete

_cache_bonjour = {"t": 0, "dati": {}}


def bonjour():
    """Nome servizio -> (uri, host) grazie a ippfind (incluso in macOS)."""
    if time.time() - _cache_bonjour["t"] < 300 and _cache_bonjour["dati"]:
        return _cache_bonjour["dati"]
    dati = {}
    for tipo in ("_ipp._tcp", "_ipps._tcp"):
        uscita = _cmd(["ippfind", tipo, "-T", "3", "--exec", "/usr/bin/printf",
                       "%s\\t%s\\t%s\\n", "{service_name}", "{service_uri}",
                       "{service_hostname}", ";"], timeout=10)
        for riga in uscita.splitlines():
            parti = riga.split("\t")
            if len(parti) == 3 and parti[0] not in dati:
                dati[parti[0]] = (parti[1], parti[2])
    _cache_bonjour["t"] = time.time()
    _cache_bonjour["dati"] = dati
    return dati


def risolvi_dns_sd(servizio, netloc):
    """Ripiego senza ippfind: dns-sd -L (sempre presente su macOS)."""
    tipo = "_ipps._tcp" if "._ipps." in netloc else "_ipp._tcp"
    uscita = _cmd(["dns-sd", "-L", servizio, tipo, "local"], timeout=3)
    m = re.search(r"can be reached at (\S+?):(\d+)", uscita)
    if not m:
        return None
    host = m.group(1).rstrip(".")
    rp = re.search(r"\brp=(\S+)", uscita)
    percorso = "/" + (rp.group(1) if rp else "ipp/print")
    schema = "ipps" if tipo == "_ipps._tcp" else "ipp"
    return ("%s://%s:%s%s" % (schema, host, m.group(2), percorso), host)


def risolvi_servizio(netloc):
    """Nome di servizio Bonjour (anche codificato, es. canon%20mg3600%20series._ipp._tcp.local.) -> (uri, host)."""
    servizio = unquote(netloc.split("@")[-1])
    servizio = re.sub(r":\d+$", "", servizio)
    servizio = re.split(r"\._(ipps?|pdl-datastream|printer|ipp-tls|uscan|uscans)\._tcp", servizio, flags=re.I)[0]
    elenco = bonjour()
    trovato = elenco.get(servizio)
    if not trovato:
        for nome, val in elenco.items():
            if nome.lower() == servizio.lower():
                trovato = val
                break
    return trovato or risolvi_dns_sd(servizio, netloc)


def e_servizio(host):
    h = (host or "").lower()
    return "%" in h or "._ipp" in h or "._tcp" in h or " " in h


def destinazione_rete(device_uri):
    """Dal device-uri di CUPS ricava (host, [url ipp da provare]) o None se e' locale."""
    if not device_uri:
        return None
    u = urlparse.urlparse(device_uri)
    schema = u.scheme.lower()
    if schema in ("usb", "file", "serial", "parallel", "cups-pdf", "pdf", "fax"):
        return None
    if schema in ("dnssd", "mdns") or e_servizio(u.netloc):
        trovato = risolvi_servizio(u.netloc)
        if not trovato:
            return None
        uri, host = trovato
        return host.rstrip("."), [uri]
    host = u.hostname
    if not host:
        return None
    url = []
    if schema in ("ipp", "ipps", "http", "https"):
        url.append("%s://%s%s%s" % (schema, host, ":%d" % u.port if u.port else "", u.path or "/"))
    url += ["ipp://%s/ipp/print" % host, "ipp://%s:631/ipp" % host, "ipps://%s/ipp/print" % host]
    return host, url


def interroga_rete(host, urls):
    """Prova IPP direttamente sulla stampante, poi SNMP."""
    risultato = {"via": None, "errore": None}
    for url in urls:
        try:
            corpo = ipp_richiesta(OP_GET_PRINTER_ATTR, uri=url, attrs=ATTR_STAMPANTE + ["all"])
            status, gruppi = ipp_decodifica(ipp_invia(url, corpo))
            pr = gruppi_di(gruppi, TAG_PRINTER)
            if status >= 0x0400 or not pr:
                continue
            a = pr[0]
            risultato.update({
                "via": "IPP", "url": url, "attr": a,
                "forniture": forniture_da_ipp(a), "vassoi": vassoi_da_ipp(a),
            })
            lav = []
            for quali in ("not-completed", "completed"):
                try:
                    cj = ipp_richiesta(OP_GET_JOBS, uri=url,
                                       extra=[(T_KEYWORD, "which-jobs", quali),
                                              (T_BOOL, "my-jobs", False),
                                              (T_INT, "limit", 40)],
                                       attrs=ATTR_LAVORO)
                    st, gj = ipp_decodifica(ipp_invia(url, cj))
                    if st < 0x0400:
                        lav.extend(lavori_da_gruppi(gj))
                except Exception:
                    pass
            visti, unici = set(), []
            for j in lav:
                if j["id"] not in visti:
                    visti.add(j["id"])
                    unici.append(j)
            risultato["lavori"] = unici
            break
        except Exception as e:
            risultato["errore"] = _msg(e)
            if isinstance(e, socket.timeout) or "timed out" in risultato["errore"]:
                break  # la stampante non risponde: inutile provare altri indirizzi
    if not risultato.get("forniture"):
        try:
            ip = socket.gethostbyname(host)
            s = snmp_stampante(ip)
            if s and (s["forniture"] or s["vassoi"]):
                risultato["snmp"] = s
                if not risultato.get("forniture"):
                    risultato["forniture"] = s["forniture"]
                if not risultato.get("vassoi"):
                    risultato["vassoi"] = s["vassoi"]
                risultato["via"] = (risultato["via"] + " + SNMP") if risultato["via"] else "SNMP"
        except Exception as e:
            risultato["errore"] = risultato["errore"] or _msg(e)
    return risultato


def connessione(device_uri):
    s = (device_uri or "").split(":", 1)[0].lower()
    return {
        "usb": "USB", "dnssd": "rete (Bonjour)", "mdns": "rete (Bonjour)",
        "ipp": "rete (IPP)", "ipps": "rete (IPP sicuro)", "socket": "rete (porta 9100)",
        "lpd": "rete (LPD)", "smb": "rete (Windows)", "http": "rete (HTTP)",
        "https": "rete (HTTPS)",
    }.get(s, s or "sconosciuta")




# ---------------------------------------------------------------- dati interni della stampante

def _walk_sicuro(ip, radice, versione, limite=60):
    try:
        return snmp_walk(ip, radice, versione, limite)
    except Exception:
        return {}


STATI_COPERCHIO = {1: "altro", 3: "aperto", 4: "chiuso", 5: "aperto (sicura)", 6: "chiuso (sicura)"}
GRAVITA_SNMP = {1: "altro", 3: "critico", 4: "avviso", 5: "avviso"}


def snmp_interni(ip):
    """Display, coperchi, vassoi di uscita, avvisi registrati, numero di serie, accensione (Printer-MIB)."""
    versione = 1
    sysd = _walk_sicuro(ip, "1.3.6.1.2.1.1", 1, 12)
    if not sysd:
        versione = 0
        sysd = _walk_sicuro(ip, "1.3.6.1.2.1.1", 0, 12)
    if not sysd:
        return None
    b = "1.3.6.1.2.1.43"
    out = {"snmp": True}
    up = sysd.get("1.3.6.1.2.1.1.3.0")
    if isinstance(up, int):
        out["acceso_sec"] = up // 100
    for v in _walk_sicuro(ip, b + ".5.1.1.17", versione, 4).values():
        if v:
            out["serie"] = v
            break
    disp = _walk_sicuro(ip, b + ".16.5.1.2", versione, 10)
    righe = [disp[k] for k in sorted(disp) if isinstance(disp[k], text_type) and disp[k].strip()]
    if righe:
        out["display"] = u" · ".join(righe)
    cop = _tabella(_walk_sicuro(ip, b + ".6.1.1", versione, 40), b + ".6.1.1")
    out["coperchi"] = [[r.get(2) or u"Coperchio", STATI_COPERCHIO.get(r.get(3), u"sconosciuto")]
                       for _, r in sorted(cop.items())]
    usc = _tabella(_walk_sicuro(ip, b + ".9.2.1", versione, 80), b + ".9.2.1")
    uscite = []
    for _, r in sorted(usc.items()):
        mx, rest = r.get(4), r.get(5)
        if rest == 0:
            st = u"pieno"
        elif isinstance(mx, int) and mx > 0 and isinstance(rest, int) and rest >= 0:
            st = u"%d%% pieno" % int(round(100.0 * (mx - rest) / mx))
        elif rest == -3:
            st = u"spazio disponibile"
        else:
            st = u"non comunicato"
        uscite.append([r.get(7) or u"Vassoio di uscita", st])
    out["uscite"] = uscite
    al = _tabella(_walk_sicuro(ip, b + ".18.1.1", versione, 160), b + ".18.1.1")
    avvisi = []
    for _, r in sorted(al.items()):
        quando = None
        if isinstance(r.get(9), int) and isinstance(up, int) and r.get(9) <= up:
            quando = time.time() - (up - r.get(9)) / 100.0
        avvisi.append({"testo": r.get(8) or (u"codice %s" % r.get(7)), "codice": r.get(7),
                       "gravita": GRAVITA_SNMP.get(r.get(2), u""), "t": quando})
    out["avvisi"] = avvisi
    vita = _walk_sicuro(ip, b + ".10.2.1.4", versione, 6)
    tot = sum(v for v in vita.values() if isinstance(v, int) and v > 0)
    if tot:
        out["pagine_totali"] = tot
    return out


FORMATI = {"iso_a3": "A3", "iso_a4": "A4", "iso_a5": "A5", "iso_a6": "A6", "na_letter": "Letter",
           "na_legal": "Legal", "na_index-4x6": "10x15", "om_small-photo": "10x15", "na_5x7": "13x18",
           "iso_b5": "B5", "iso_dl": "DL", "na_number-10": "busta n.10", "na_govt-letter": "8x10",
           "na_super-b": "A3+", "iso_c5": "C5", "na_oficio": "Oficio"}


def interni_da_ipp(a):
    out = {}
    up = primo(a, "printer-up-time")
    if isinstance(up, int) and up > 0:
        out["acceso_sec"] = up
    msg = primo(a, "printer-state-message")
    if msg:
        out["display"] = msg
    dev = primo(a, "printer-device-id") or ""
    m = re.search(r"(?:SN|SERN|SERIALNUMBER):([^;]+)", dev, re.I)
    if m:
        out["serie"] = m.group(1).strip()
    tot = primo(a, "printer-impressions-completed")
    if isinstance(tot, int) and tot > 0:
        out["pagine_totali"] = tot
    fogli = primo(a, "printer-media-sheets-completed")
    if isinstance(fogli, int) and fogli > 0:
        out["fogli_totali"] = fogli
    col = primo(a, "printer-impressions-completed-col")
    if isinstance(col, dict):
        def p(k):
            v = col.get(k)
            return v[0] if v and isinstance(v[0], int) else None
        if p("full-color") is not None:
            out["pagine_colore"] = p("full-color")
        if p("monochrome") is not None:
            out["pagine_bn"] = p("monochrome")
    avvisi = []
    descr = a.get("printer-alert-description") or []
    for i, s in enumerate(a.get("printer-alert") or []):
        kv = _kv(s)
        testo = descr[i] if i < len(descr) and descr[i] else (kv.get("code") or "avviso")
        grav = {"critical": u"critico", "warning": u"avviso", "report": u"informazione"}.get(kv.get("severity", ""), kv.get("severity", ""))
        avvisi.append({"testo": testo, "codice": kv.get("code"), "gravita": grav, "t": None})
    if avvisi:
        out["avvisi"] = avvisi
    for k, v in a.items():
        if "temperature" in k and v and v[0] is not None:
            out["temperatura"] = text_type(v[0])
    uscite = []
    for s in a.get("printer-output-tray") or []:
        kv = _kv(s)
        mx, rest = _int(kv.get("maxcapacity")), _int(kv.get("remaining"))
        if rest == 0:
            st = u"pieno"
        elif mx and mx > 0 and rest is not None and rest >= 0:
            st = u"%d%% pieno" % int(round(100.0 * (mx - rest) / mx))
        else:
            st = u"spazio disponibile"
        uscite.append([kv.get("name") or u"Vassoio di uscita", st])
    if uscite:
        out["uscite"] = uscite
    formati = []
    for mm in a.get("media-supported") or []:
        for chiave, nome in FORMATI.items():
            if mm and mm.startswith(chiave) and nome not in formati:
                formati.append(nome)
    if formati:
        out["carta"] = u", ".join(formati[:8])
    lati = a.get("sides-supported") or []
    if any(x and x.startswith("two-sided") for x in lati):
        out["fronte_retro"] = True
    return out


_mac = {}


def indirizzo_mac(ip):
    if not ip or ip in _mac:
        return _mac.get(ip)
    out = _cmd(["arp", "-n", ip], timeout=3)
    m = re.search(r"at ([0-9a-fA-F]{1,2}(?::[0-9a-fA-F]{1,2}){5})", out)
    _mac[ip] = u":".join(p.zfill(2) for p in m.group(1).split(":")).upper() if m else None
    return _mac[ip]


def ip_di(host):
    try:
        return socket.gethostbyname(host)
    except Exception:
        return None


def durata(sec):
    if not sec:
        return None
    g, r = divmod(int(sec), 86400)
    o, r = divmod(r, 3600)
    m = r // 60
    if g:
        return u"%d %s %d %s" % (g, u"giorno" if g == 1 else u"giorni", o, u"ora" if o == 1 else u"ore")
    if o:
        return u"%d %s %d min" % (o, u"ora" if o == 1 else u"ore", m)
    return u"%d min" % m


# ---------------------------------------------------------------- impostazioni

FILE_IMP = os.path.join(cartella_dati(), "impostazioni.json")
SCELTE = {"livelli": ("auto", "verticale", "orizzontale"),
          "font": ("figtree", "sistema", "helvetica", "avenir", "gill", "verdana", "georgia"),
          "font_num": ("fira", "menlo", "courier", "testo"),
          "lingua": ("auto", "it", "en", "es")}
IMP_BASE = {"ss_mac": True, "sveglio": True, "rete": 60, "livelli": "auto", "font": "figtree", "font_num": "fira", "pieno_avvio": False,
            "salva": False, "min": 5, "sec": True, "sveglia": True, "freq": 3, "forn": 120,
            "suono": False, "soglia": 15, "agg_auto": True, "rete_ip": False, "lingua": "auto"}
IMP = dict(IMP_BASE)


def carica_imp():
    try:
        with open(FILE_IMP, "rb") as f:
            d = json.loads(to_text(f.read()))
        # dalla 4.4 i controlli sono piu' radi: i vecchi tempi salvati non si ricaricano
        vecchie = d.get("v", 0) < 44
        for k in IMP_BASE:
            if k not in d or (vecchie and k in ("freq", "rete", "forn")):
                continue
            if k in SCELTE:
                if to_text(d[k]) in SCELTE[k]:
                    IMP[k] = to_text(d[k])
            elif type(d[k]) == type(IMP_BASE[k]):
                IMP[k] = d[k]
    except Exception:
        pass


def salva_imp(nuove):
    for k, v in nuove.items():
        if k not in IMP_BASE:
            continue
        base = IMP_BASE[k]
        try:
            if k in SCELTE:
                if to_text(v) in SCELTE[k]:
                    IMP[k] = to_text(v)
            elif isinstance(base, bool):
                IMP[k] = v in ("1", "true", "si", True)
            elif isinstance(base, int):
                IMP[k] = max(1, min(240, int(v)))
        except (TypeError, ValueError):
            pass
    try:
        with open(FILE_IMP, "wb") as f:
            d = dict(IMP)
            d["v"] = 44
            f.write(to_bytes(json.dumps(d)))
    except Exception:
        pass
    lingue.imposta(IMP["lingua"])
    STATO.agg_forniture.set()
    SVEGLIO.imposta(IMP["sveglio"])


carica_imp()
import lingue  # noqa: E402
lingue.imposta(IMP["lingua"])
import rete as RETE_MOD  # noqa: E402  (stesso cartella del programma)
import preferenze as PREF  # noqa: E402
import aggiorna as AGG_MOD  # noqa: E402
CARTELLA_ICONE = os.path.join(cartella_dati(), "icone")
_icone = {"t": 0, "dati": {}}


def icona_di(coda):
    """Percorso del PNG dell'icona (ricontrollato ogni 10 minuti), o None."""
    if time.time() - _icone["t"] > 600:
        _icone["dati"] = {}
        _icone["t"] = time.time()
    if coda not in _icone["dati"]:
        try:
            _icone["dati"][coda] = PREF.icona_png(coda, NOMI.get(coda, coda), CARTELLA_ICONE)
        except Exception:
            _icone["dati"][coda] = None
    return _icone["dati"][coda]
SVEGLIO = RETE_MOD.Sveglio()
STORIA = RETE_MOD.Storia()


# ---------------------------------------------------------------- stato rapido delle stampanti di rete

ATTR_STATO_RAPIDO = ["printer-state", "printer-state-reasons", "printer-state-message",
                     "queued-job-count", "printer-make-and-model"]


_finiti_disp = {}


def coda_dispositivo(url):
    """Lettura veloce di stato e coda direttamente dalla stampante via IPP."""
    inizio = time.time()
    corpo = ipp_richiesta(OP_GET_PRINTER_ATTR, uri=url, attrs=ATTR_STATO_RAPIDO)
    status, gruppi = ipp_decodifica(ipp_invia(url, corpo, timeout=3))
    lat = int(round((time.time() - inizio) * 1000))
    pr = gruppi_di(gruppi, TAG_PRINTER)
    if status >= 0x0400 or not pr:
        raise IOError("risposta IPP %04x" % status)
    a = pr[0]
    lav = []
    elenco = [("not-completed", 50)]
    # i lavori finiti della stampante si chiedono ogni 30 secondi, non a ogni giro
    if time.time() - _finiti_disp.get(url, 0) > 30:
        _finiti_disp[url] = time.time()
        elenco.append(("completed", 20))
    for quali, limite in elenco:
        try:
            cj = ipp_richiesta(OP_GET_JOBS, uri=url,
                               extra=[(T_KEYWORD, "which-jobs", quali),
                                      (T_BOOL, "my-jobs", False),
                                      (T_INT, "limit", limite)],
                               attrs=ATTR_LAVORO)
            st, gj = ipp_decodifica(ipp_invia(url, cj, timeout=3))
            if st < 0x0400:
                lav.extend(lavori_da_gruppi(gj))
        except Exception:
            pass
    visti, unici = set(), []
    for j in lav:
        if j["id"] not in visti:
            visti.add(j["id"])
            unici.append(j)
    return {"stato": primo(a, "printer-state"), "motivi": traduci_motivi(a.get("printer-state-reasons")),
            "messaggio": primo(a, "printer-state-message", ""), "lavori": unici, "ipp": True, "lat": lat}


def stampa_snmp(host):
    """Per le stampanti senza IPP: sta stampando? (Host Resources MIB, hrPrinterStatus)."""
    inizio = time.time()
    ip = socket.gethostbyname(host)
    righe = snmp_walk(ip, "1.3.6.1.2.1.25.3.5.1.1", 1, limite=3) or \
        snmp_walk(ip, "1.3.6.1.2.1.25.3.5.1.1", 0, limite=3)
    valori = [v for v in righe.values() if isinstance(v, int)]
    if not valori:
        raise IOError("nessuna risposta SNMP")
    v = valori[0]
    return {"stato": 4 if v == 4 else (3 if v in (3, 5) else None), "motivi": [], "lavori": [],
            "ipp": False, "riscaldamento": v == 5, "lat": int(round((time.time() - inizio) * 1000))}


def segna_lavori_dispositivo(lavori, coda):
    io = _utente()
    for j in lavori:
        j["fonte"] = "stampante"
        j["coda"] = coda
        if j["computer"]:
            j["remoto"] = not e_locale(j["computer"])
            if j["remoto"]:
                j["computer"] = nome_computer(j["computer"])
        else:
            j["remoto"] = bool(j["utente"]) and j["utente"] != io
        j["via"] = "diretta"
    return lavori


def stesso_lavoro(a, b):
    na = (a.get("documento") or "").strip().lower()
    nb = (b.get("documento") or "").strip().lower()
    return na and na == nb and na != "(senza nome)"


# ---------------------------------------------------------------- stato condiviso

class Stato(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.cups = None             # lista di attributi stampante da CUPS
        self.lavori_cups = []
        self.errori = []
        self.rete = {}               # coda -> risultato di interroga_rete (forniture e dati interni)
        self.dispositivi = {}        # coda -> stato rapido letto dalla stampante
        self.destinazioni = {}       # device-uri -> (host, urls, istante)
        self.ultimo_ping = time.time()
        self.agg_forniture = threading.Event()
        self.ultima_forniture = 0
        self.ultimo_cups = 0
        self.velocita = {}           # chiave lavoro -> (istante, pagine) del primo avanzamento visto

    def destinazione(self, uri):
        d = self.destinazioni.get(uri)
        if d and time.time() - d[2] < 600:
            return d[0], d[1]
        r = destinazione_rete(uri)
        if r:
            self.destinazioni[uri] = (r[0], r[1], time.time())
            return r
        self.destinazioni[uri] = (None, None, time.time())
        return None, None


STATO = Stato()


# ---------------------------------------------------------------- registro eventi

FILE_EVENTI = os.path.join(cartella_dati(), "eventi.json")


class Registro(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.eventi = []
        self.sporco = False
        self.lavori = {}
        self.motivi = {}
        self.ragg = {}
        self.sotto = {}
        self.pronto_cups = False
        self.pronto_disp = set()
        self.pronto_stampanti = False
        try:
            with open(FILE_EVENTI, "rb") as f:
                self.eventi = json.loads(to_text(f.read()))
        except Exception:
            self.eventi = []

    def aggiungi(self, coda, livello, testo, tipo=None):
        e = {"t": time.time(), "coda": coda, "nome": NOMI.get(coda, coda) if coda else u"Rete",
             "livello": livello, "testo": testo}
        if tipo:
            e["tipo"] = tipo
        with self.lock:
            self.eventi.insert(0, e)
            limite = time.time() - 90 * 86400
            self.eventi = [x for x in self.eventi[:4000] if x.get("t", 0) > limite]
            self.sporco = True

    def salva(self):
        with self.lock:
            if not self.sporco:
                return
            testo = json.dumps(self.eventi)
            self.sporco = False
        try:
            tmp = FILE_EVENTI + ".tmp"
            with open(tmp, "wb") as f:
                f.write(to_bytes(testo))
            os.rename(tmp, FILE_EVENTI)
        except Exception:
            pass

    def elenco(self, coda=None, limite=80):
        with self.lock:
            return [dict(e) for e in self.eventi if coda is None or e.get("coda") == coda][:limite]

    def controlla_lavori(self, lavori, primo_giro):
        nuove = False
        for j in lavori:
            if j.get("fonte") == "stampante" and not j.get("remoto"):
                continue      # gia' visto come lavoro di CUPS
            chiave = chiave_lavoro(j)
            st = j.get("stato_codice")
            prima = self.lavori.get(chiave)
            self.lavori[chiave] = st
            if primo_giro or prima == st:
                continue
            doc = j.get("documento") or u"(senza nome)"
            chi = u" · ".join(x for x in (j.get("utente"), j.get("computer") if j.get("remoto") else u"questo Mac") if x)
            if j.get("via") == "diretta":
                chi += u" (diretta)"
            coda = j.get("coda")
            if st == 5 and prima != 5:
                self.aggiungi(coda, "stampa", u"iniziata %s da %s" % (doc, chi))
                nuove = True
            elif prima is None and st in (3, 4):
                self.aggiungi(coda, "info", u"in coda %s da %s" % (doc, chi))
                nuove = True
            elif st == 9:
                pag = j.get("pagine")
                self.aggiungi(coda, "ok", u"completata %s%s da %s" % (doc, (u" (%d pagine)" % pag) if pag else u"", chi))
            elif st == 7 and prima is not None:
                self.aggiungi(coda, "avviso", u"annullata %s da %s" % (doc, chi))
            elif st == 8 and prima is not None:
                self.aggiungi(coda, "errore", u"interrotta %s da %s" % (doc, chi))
            elif st == 6 and prima is not None:
                self.aggiungi(coda, "avviso", u"ferma %s" % doc)
        if len(self.lavori) > 5000:
            self.lavori = dict(list(self.lavori.items())[-2000:])
        return nuove

    def controlla_stampanti(self, stampanti):
        nuovi_errori = False
        for s in stampanti:
            coda = s["coda"]
            codici = dict((m["codice"], m) for m in s["motivi"] if m["codice"] not in ("paused", "none"))
            prima = self.motivi.get(coda)
            self.motivi[coda] = codici
            ferma = s.get("stato_codice") == 5
            fp = self.motivi.get(coda + "#ferma")
            self.motivi[coda + "#ferma"] = ferma
            if self.pronto_stampanti and fp is not None and fp != ferma:
                self.aggiungi(coda, "avviso" if ferma else "ok", u"coda messa in pausa sul Mac" if ferma else u"coda ripresa")
            ragg = s.get("raggiungibile")
            pr = self.ragg.get(coda)
            self.ragg[coda] = ragg
            if self.pronto_stampanti:
                if prima is not None:
                    for c, m in codici.items():
                        if c not in prima:
                            liv = "errore" if m["gravita"] == "errore" else "avviso"
                            self.aggiungi(coda, liv, m["testo"])
                            if liv == "errore":
                                nuovi_errori = True
                    for c, m in prima.items():
                        if c not in codici:
                            self.aggiungi(coda, "ok", u"risolto: %s" % m["testo"])
                if pr is not None and ragg is False and pr is not False:
                    self.aggiungi(coda, "errore", u"non risponde", "rete")
                    nuovi_errori = True
                elif pr is False and ragg:
                    self.aggiungi(coda, "ok", u"di nuovo raggiungibile", "rete")
            for f in s["forniture"]:
                if f.get("gruppo") != "inchiostro" or f.get("percentuale") is None:
                    continue
                chiave = (coda, f["nome"])
                sotto = f["percentuale"] <= IMP["soglia"]
                if self.pronto_stampanti and sotto and self.sotto.get(chiave) is False:
                    self.aggiungi(coda, "avviso", u"%s sotto il %d%% (%d%%)" % (f["nome"], IMP["soglia"], f["percentuale"]))
                self.sotto[chiave] = sotto
        self.pronto_stampanti = True
        return nuovi_errori


NOMI = {}
REGISTRO = Registro()


def avvisa(nuove_stampe, nuovi_errori):
    if nuove_stampe and IMP["sveglia"]:
        try:
            RETE_MOD.riaccendi_schermo(IMP["ss_mac"])
        except Exception as e:
            sys.stderr.write("riaccensione: %s\n" % _msg(e))
        if MODALITA.get("sveglia"):
            try:
                MODALITA["sveglia"]()
            except Exception:
                pass
    if nuovi_errori and IMP["suono"] and MODALITA.get("suono"):
        try:
            MODALITA["suono"]()
        except Exception:
            pass


# ---------------------------------------------------------------- cicli di lettura

def ciclo_cups():
    primo = True
    while True:
        errori = []
        try:
            stampanti = stampanti_cups()
        except Exception as e:
            errori.append("CUPS non risponde via IPP (%s): uso lpstat." % _msg(e))
            stampanti = stampanti_lpstat()
        for a in stampanti:
            nome = primo_val(a, "printer-name", "")
            NOMI[nome] = primo_val(a, "printer-info") or nome
        nuove = False
        try:
            lavori = classifica(lavori_cups(stampanti))
            for j in lavori:
                j["fonte"] = "cups"
                j["via"] = "mac"
            aggiorna_storico(lavori)
            nuove = REGISTRO.controlla_lavori(lavori, primo)
            primo = False
        except Exception as e:
            errori.append("Non riesco a leggere le code di CUPS: %s" % _msg(e))
            lavori = []
        with STATO.lock:
            STATO.cups = stampanti
            STATO.lavori_cups = lavori
            STATO.errori = errori
            STATO.ultimo_cups = time.time()
        avvisa(nuove, False)
        time.sleep(max(1, IMP["freq"]))


primo_val = primo


def stampanti_di_rete():
    with STATO.lock:
        elenco = list(STATO.cups or [])
    out = []
    for a in elenco:
        uri = primo_val(a, "device-uri", "")
        host, urls = STATO.destinazione(uri)
        if host:
            out.append((primo_val(a, "printer-name", ""), host, urls, uri))
    return out


_ultimo_giro = {}


def ciclo_dispositivi():
    """Chiede a ogni stampante di rete cosa sta stampando."""
    while True:
        def lavora(coda, host, urls, uri=""):
            with STATO.lock:
                url_ok = (STATO.rete.get(coda) or {}).get("url")
                via = (STATO.rete.get(coda) or {}).get("via") or ""
            ris = None
            try:
                if url_ok:
                    ris = coda_dispositivo(url_ok)
                elif "SNMP" in via:
                    ris = stampa_snmp(host)
            except Exception as e:
                ris = {"errore": _msg(e)}
            if ris is None:
                # nessun canale per i lavori: misura almeno se la stampante risponde in rete
                ms = None
                m = re.match(r"^(\w+)://[^/:]+(?::(\d+))?", uri or "")
                if m and m.group(2):
                    porte = [int(m.group(2))]
                else:
                    schema = m.group(1).lower() if m else ""
                    porte = {"socket": [9100], "lpd": [515], "http": [80], "https": [443]}.get(schema, [631, 9100, 80])
                for porta in porte:
                    ms = RETE_MOD.tcp_ms(host, porta, 1.0, False)
                    if ms is not None:
                        break
                STORIA.segna("st:" + coda, ms)
                return
            ris["t"] = time.time()
            STORIA.segna("st:" + coda, None if ris.get("errore") else ris.get("lat"))
            if ris.get("lavori"):
                segna_lavori_dispositivo(ris["lavori"], coda)
                try:
                    aggiorna_storico([j for j in ris["lavori"] if j.get("remoto")])
                except Exception:
                    pass
                nuove = REGISTRO.controlla_lavori(ris["lavori"], coda not in REGISTRO.pronto_disp)
                REGISTRO.pronto_disp.add(coda)
                avvisa(nuove, False)
            with STATO.lock:
                if ris.get("errore") and coda in STATO.dispositivi and not STATO.dispositivi[coda].get("errore"):
                    ris["ultimo_ok"] = STATO.dispositivi[coda].get("t")
                elif ris.get("errore"):
                    ris["ultimo_ok"] = (STATO.dispositivi.get(coda) or {}).get("ultimo_ok")
                STATO.dispositivi[coda] = ris

        # chi controllare in questo giro: ogni pochi secondi solo le stampanti che hanno lavori,
        # le altre ogni 20 secondi, quelle che non rispondono ogni minuto
        adesso = time.time()
        with STATO.lock:
            occupate = set(j.get("coda") for j in (STATO.lavori_cups or []) if j.get("stato_codice") in ATTIVI)
            disp = dict(STATO.dispositivi)
        da_fare = []
        for x in stampanti_di_rete():
            coda = x[0]
            d = disp.get(coda) or {}
            ultimo = d.get("t") or _ultimo_giro.get(coda, 0)
            if d.get("errore"):
                ogni = 60
            elif coda in occupate or any(j.get("stato_codice") in ATTIVI for j in (d.get("lavori") or [])):
                ogni = max(3, IMP["freq"])
            else:
                ogni = 20
            if adesso - _ultimo_giro.get(coda, 0) >= ogni or not ultimo:
                _ultimo_giro[coda] = adesso
                da_fare.append(x)
        fili = [threading.Thread(target=lavora, args=x) for x in da_fare]
        for f in fili:
            f.daemon = True
            f.start()
        for f in fili:
            f.join(10)
        time.sleep(max(3, IMP["freq"]))


def ciclo_forniture():
    """Legge forniture, vassoi e dati interni dalle stampanti di rete (ogni minuto o come impostato)."""
    while STATO.cups is None:
        time.sleep(0.5)
    while True:
        def lavora(coda, host, urls, uri=""):
            r = interroga_rete(host, urls)
            r["host"] = host
            r["ip"] = ip_di(host)
            r["t"] = time.time()
            interni = {}
            if r.get("attr"):
                interni.update(interni_da_ipp(r["attr"]))
            if r["ip"]:
                try:
                    sn = snmp_interni(r["ip"])
                except Exception:
                    sn = None
                if sn:
                    for k, v in sn.items():
                        if v or k not in interni:
                            interni[k] = v
                r["mac"] = indirizzo_mac(r["ip"])
            r["interni"] = interni
            if r.get("lavori"):
                segna_lavori_dispositivo(r["lavori"], coda)
            with STATO.lock:
                STATO.rete[coda] = r
        fili = [threading.Thread(target=lavora, args=x) for x in stampanti_di_rete()]
        for f in fili:
            f.daemon = True
            f.start()
        for f in fili:
            f.join(40)
        STATO.ultima_forniture = time.time()
        STATO.agg_forniture.wait(max(30, IMP["forn"]))
        STATO.agg_forniture.clear()


_noti = {"t": 0, "dati": {}}


def computer_noti():
    if time.time() - _noti["t"] > 300:
        _noti["dati"] = _computer_noti()
        _noti["t"] = time.time()
    return _noti["dati"]


def _computer_noti():
    """Computer da cui sono arrivate stampe (ultimi 30 giorni): nome -> (indirizzo, ultima stampa, stampe oggi)."""
    oggi = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    limite = time.time() - 30 * 86400
    noti = {}
    with _lock_storico:
        for j in carica_storico().values():
            pc = j.get("computer")
            if not j.get("remoto") or not pc or (j.get("creato") or 0) < limite:
                continue
            m = re.match(r"^(.*) \(([0-9a-fA-F:.]+)\)$", pc)
            nome, ind = (m.group(1), m.group(2)) if m else (pc, pc)
            v = noti.setdefault(nome, {"ind": ind, "ultima": 0, "oggi": 0, "stampe": 0, "stampanti": {}})
            v["ultima"] = max(v["ultima"], j.get("creato") or 0)
            v["stampe"] += 1
            if j.get("coda"):
                v["stampanti"][j["coda"]] = v["stampanti"].get(j["coda"], 0) + 1
            if (j.get("creato") or 0) >= oggi:
                v["oggi"] += 1
    return noti


RETE = {"mac": None, "router_ms": None, "internet_ms": None, "dns": None, "computer": [], "t": 0,
        "bonjour": {}, "bonjour_t": 0, "stato_pc": {}, "stato_net": None}


def ciclo_rete():
    """Controlla questo Mac, il router, internet e i computer della rete (ogni 30 secondi o come impostato)."""
    time.sleep(3)
    primo = True
    while True:
        try:
            info = RETE_MOD.info_mac()
            router_ms = RETE_MOD.ping(info["router"]) if info.get("router") else None
            net_ms, dns = RETE_MOD.misura_internet()
            STORIA.segna("router", router_ms)
            STORIA.segna("internet", net_ms)
            net_ok = net_ms is not None and dns
            if not primo and RETE["stato_net"] is not None and net_ok != RETE["stato_net"]:
                REGISTRO.aggiungi(None, "ok" if net_ok else "errore",
                                  u"internet di nuovo raggiungibile" if net_ok else u"internet non raggiungibile", "rete")
            RETE["stato_net"] = net_ok
            if time.time() - RETE["bonjour_t"] > 900:
                RETE["bonjour"] = RETE_MOD.scopri_computer()
                RETE["bonjour_t"] = time.time()
            noti = computer_noti()
            elenco = {}
            for nome, v in noti.items():
                elenco[nome] = {"nome": nome, "ind": v["ind"], "ultima": v["ultima"], "oggi": v["oggi"],
                                "stampe": v["stampe"], "tipo": RETE_MOD.tipo_da_nome(nome), "noto": True,
                                "stampanti": v["stampanti"]}
            for nome, servizio in RETE["bonjour"].items():
                if e_locale(nome) or nome.lower() in [n.lower() for n in elenco]:
                    continue
                if any(nome.lower() == (NOMI.get(c) or c).lower() for c in NOMI):
                    continue
                elenco[nome] = {"nome": nome, "ind": None, "ultima": 0, "oggi": 0, "stampe": 0,
                                "tipo": RETE_MOD.tipo_da_nome(nome, servizio), "noto": False, "stampanti": {}}

            def misura(c):
                ind = c["ind"]
                if not ind or not re.match(r"^[0-9.]+$", ind):
                    ind = RETE_MOD.risolvi(c["ind"] or c["nome"]) or ind
                c["ip"] = ind if ind and re.match(r"^[0-9.]+$", ind) else None
                c["ms"] = RETE_MOD.raggiungi(c["ip"]) if c["ip"] else None
                STORIA.segna("pc:" + c["nome"], c["ms"])
            # al massimo 4 controlli insieme
            tutti = list(elenco.values())
            for i in range(0, len(tutti), 4):
                fili = [threading.Thread(target=misura, args=(c,)) for c in tutti[i:i + 4]]
                for f in fili:
                    f.daemon = True
                    f.start()
                for f in fili:
                    f.join(10)
            adesso = time.time()
            for c in elenco.values():
                on = c.get("ms") is not None
                prima = RETE["stato_pc"].get(c["nome"])
                if prima is None or prima[0] != on:
                    if prima is not None and c["noto"] and not primo:
                        REGISTRO.aggiungi(None, "ok" if on else "avviso",
                                          u"%s è %s" % (c["nome"], u"tornato in rete" if on else u"uscito dalla rete"), "rete")
                    RETE["stato_pc"][c["nome"]] = (on, adesso)
                c["on"] = on
                c["da"] = RETE["stato_pc"][c["nome"]][1]
            RETE.update({"mac": info, "router_ms": router_ms, "internet_ms": net_ms, "dns": dns,
                         "computer": sorted(elenco.values(), key=lambda c: (not c["noto"], not c["on"], c["nome"].lower())),
                         "t": adesso})
            primo = False
        except Exception as e:
            sys.stderr.write("rete: %s\n" % _msg(e))
        time.sleep(max(10, IMP["rete"]))


def dati_rete():
    mac = RETE.get("mac") or {}
    wifi = mac.get("wifi") or {}
    with STATO.lock:
        cups = list(STATO.cups or [])
        rete = dict(STATO.rete)
    # come e' collegata ogni stampante a questo Mac
    servite, da_altri = [], {}
    for a in cups:
        coda = primo_val(a, "printer-name", "")
        uri = primo_val(a, "device-uri", "") or ""
        schema = uri.split(":")[0].lower()
        r = rete.get(coda) or {}
        if schema == "usb":
            tipo = u"USB"
        elif schema in ("dnssd", "mdns"):
            tipo = u"Bonjour"
        elif schema in ("file", ""):
            tipo = u"locale"
        else:
            tipo = u"rete"
        voce = {"coda": coda, "nome": NOMI.get(coda, coda), "tipo": tipo, "proto": schema.upper(),
                "condivisa": bool(primo_val(a, "printer-is-shared")), "stato": primo_val(a, "printer-state", 3),
                "ip": r.get("ip") or r.get("host")}
        # stampante condivisa da un altro computer: l'indirizzo punta a una coda CUPS (/printers/...) o a un servizio _printer
        m = re.match(r"^\w+://([^/:]+)[^/]*/(printers|classes)/", uri)
        if m or "._printer." in uri or "%40" in uri:
            host = m.group(1) if m else uri.split("//")[-1].split(".")[0]
            host = re.sub(r"%[0-9A-Fa-f]{2}", " ", host).replace(".local", "").strip()
            voce["via"] = host
            da_altri.setdefault(host, []).append(voce)
        else:
            servite.append(voce)
    computer = []
    for c in RETE["computer"]:
        x = dict(c)
        x["storia"] = STORIA.leggi("pc:" + c["nome"])
        usate = sorted(((NOMI.get(k, k), k, n) for k, n in (c.get("stampanti") or {}).items()), key=lambda t: -t[2])
        x["stampanti"] = [{"nome": n, "coda": k, "stampe": q} for n, k, q in usate]
        x["condivide"] = []
        for host, lst in da_altri.items():
            if PREF.norm(host) and (PREF.norm(host) in PREF.norm(c["nome"]) or PREF.norm(c["nome"]) in PREF.norm(host)):
                x["condivide"] = lst
        computer.append(x)
    nomi_pc = [PREF.norm(c["nome"]) for c in computer]
    for host, lst in da_altri.items():
        if not any(PREF.norm(host) in n or n in PREF.norm(host) for n in nomi_pc if n):
            computer.append({"nome": host, "ip": None, "on": None, "ms": None, "tipo": u"computer", "noto": False,
                             "stampanti": [], "condivide": lst, "storia": STORIA.leggi("pc:" + host),
                             "ultima": 0, "oggi": 0, "stampe": 0, "da": None})
    stampanti = []
    for a in cups:
        coda = primo_val(a, "printer-name", "")
        r = rete.get(coda) or {}
        if not r.get("host"):
            continue
        stampanti.append({"coda": coda, "nome": NOMI.get(coda, coda), "ip": r.get("ip") or r.get("host"),
                          "proto": (r.get("via") or "").replace(" + SNMP", "") or
                          (primo_val(a, "device-uri", "").split(":")[0].upper() or u"–"),
                          "storia": STORIA.leggi("st:" + coda)})
    return {
        "aggiornato": RETE["t"], "ogni": IMP["rete"],
        "mac": {"ip": mac.get("ip"), "router": mac.get("router"), "via": mac.get("via"), "collegato": mac.get("collegato"),
                "wifi": wifi.get("nome"), "rssi": wifi.get("rssi"), "qualita": RETE_MOD.qualita_segnale(wifi.get("rssi")),
                "canale": wifi.get("canale"), "velocita": wifi.get("velocita")},
        "router_ms": RETE["router_ms"], "internet_ms": RETE["internet_ms"], "dns": RETE["dns"],
        "router": STORIA.leggi("router"), "internet": STORIA.leggi("internet"),
        "computer": computer, "stampanti": stampanti, "servite": servite, "nome_mac": nome_questo_mac(),
        "condivise": len([1 for a in cups if primo_val(a, "printer-is-shared")]),
        "eventi": [e for e in REGISTRO.elenco(limite=400) if e.get("tipo") == "rete"][:30],
    }


_nome_mac = []


def nome_questo_mac():
    if _nome_mac:
        return _nome_mac[0]
    _nome_mac.append(_nome_mac_leggi())
    return _nome_mac[0]


def _nome_mac_leggi():
    try:
        n = subprocess.check_output(["scutil", "--get", "ComputerName"]).strip()
        return to_text(n)
    except Exception:
        return to_text(socket.gethostname()).split(".")[0]


def caratteristiche(coda):
    """Tutte le caratteristiche che CUPS (e la stampante, se risponde in IPP) dichiarano per questa coda."""
    uri = "ipp://localhost/printers/" + coda
    righe = []
    visti = set()
    with STATO.lock:
        r = dict(STATO.rete.get(coda) or {})
    fonti = [("Mac", CUPS_URL + "printers/" + coda, uri, None)]
    if r.get("attr"):
        fonti.append(("Stampante", None, None, r["attr"]))   # gia' letti dalla stampante con l'ultimo giro
    for fonte, url, puri, pronti in fonti:
        if pronti is not None:
            gr = [pronti]
        else:
            try:
                dati = ipp_invia(url, ipp_richiesta(OP_GET_PRINTER_ATTR, uri=puri, attrs=["all"]), timeout=6)
                _, gruppi = ipp_decodifica(dati)
                gr = gruppi_di(gruppi, TAG_PRINTER)
            except Exception:
                continue
        if not gr:
            continue
        for k in sorted(gr[0].keys()):
            if k in visti:
                continue
            visti.add(k)
            v = gr[0][k]
            if not isinstance(v, list):
                v = [v]
            testi = []

            def t(y):
                return to_text(y) if isinstance(y, (bytes, type(u""))) else to_text(str(y))
            for x in v:
                if isinstance(x, dict):
                    testi.append(u"{" + u", ".join(u"%s: %s" % (t(a), t(b)) for a, b in sorted(x.items())) + u"}")
                elif isinstance(x, bool):
                    testi.append(u"sì" if x else u"no")
                elif isinstance(x, list):
                    testi.append(u"-".join(t(y) for y in x))
                else:
                    testi.append(t(x))
            val = u", ".join(testi)
            # tempi di CUPS: secondi dal 1970 -> data leggibile
            if (k.endswith("-time") or k == "printer-up-time") and len(v) == 1 and isinstance(v[0], int) and v[0] > 10 ** 9:
                val = to_text(time.strftime("%d/%m/%Y %H:%M", time.localtime(v[0])))
            if len(val) > 600:
                val = val[:600] + u"…"
            righe.append({"chiave": k, "etichetta": ETICHETTE.get(k, u""), "valore": val, "fonte": fonte})
    righe.sort(key=lambda x: (x["etichetta"] == u"", x["etichetta"] or x["chiave"]))
    return righe


ETICHETTE = {
    "printer-make-and-model": u"Modello", "printer-info": u"Nome", "printer-location": u"Posizione",
    "printer-name": u"Coda", "device-uri": u"Indirizzo del dispositivo", "printer-uri-supported": u"Indirizzi IPP",
    "printer-state": u"Stato", "printer-state-reasons": u"Motivi dello stato", "printer-state-message": u"Messaggio",
    "printer-is-shared": u"Condivisa in rete", "printer-is-accepting-jobs": u"Accetta lavori",
    "queued-job-count": u"Lavori in coda", "printer-up-time": u"Orologio della stampante",
    "printer-firmware-string-version": u"Firmware", "printer-firmware-version": u"Firmware",
    "printer-serial-number": u"Numero di serie", "printer-device-id": u"Identificativo IEEE 1284",
    "media-supported": u"Formati carta", "media-default": u"Formato predefinito", "media-ready": u"Carta caricata",
    "media-source-supported": u"Vassoi", "sides-supported": u"Fronte e retro", "sides-default": u"Fronte e retro predefinito",
    "color-supported": u"Colore", "print-color-mode-supported": u"Modi colore", "print-color-mode-default": u"Modo colore predefinito",
    "print-quality-supported": u"Qualità", "print-quality-default": u"Qualità predefinita",
    "printer-resolution-supported": u"Risoluzioni", "printer-resolution-default": u"Risoluzione predefinita",
    "copies-supported": u"Copie", "document-format-supported": u"Formati di file accettati",
    "marker-names": u"Forniture", "marker-levels": u"Livelli forniture", "marker-colors": u"Colori forniture",
    "marker-types": u"Tipi di fornitura", "printer-supply-info-uri": u"Pagina delle forniture",
    "printer-more-info": u"Pagina della stampante", "printer-more-info-manufacturer": u"Sito del produttore",
    "pages-per-minute": u"Pagine al minuto", "pages-per-minute-color": u"Pagine al minuto a colori",
    "printer-dns-sd-name": u"Nome Bonjour", "printer-uuid": u"UUID", "job-sheets-default": u"Pagine di separazione",
    "number-up-supported": u"Pagine per foglio", "orientation-requested-supported": u"Orientamenti",
    "finishings-supported": u"Finiture", "output-bin-supported": u"Raccoglitori di uscita",
    "printer-kind": u"Tipo di stampante", "printer-icons": u"Icone", "printer-commands": u"Comandi",
    "printer-type": u"Tipo (codice CUPS)", "printer-state-change-time": u"Ultimo cambio di stato",
    "printer-config-change-time": u"Ultima modifica della configurazione", "ppd-name": u"Driver (PPD)",
}


def riassunto_rete():
    pcs = [c for c in RETE["computer"] if c["noto"]] or RETE["computer"]
    return {"ok": bool(RETE["stato_net"]) if RETE["t"] else None, "ms": RETE["internet_ms"],
            "pc_on": len([c for c in pcs if c.get("on")]), "pc_tot": len(pcs), "t": RETE["t"]}


def ciclo_eventi():
    """Confronta lo stato delle stampanti con quello precedente e registra cosa cambia."""
    while STATO.cups is None or (stampanti_di_rete() and not STATO.rete):
        time.sleep(1)
    time.sleep(2)
    while True:
        try:
            errori = REGISTRO.controlla_stampanti(componi(leggero=True)["stampanti"])
            avvisa(False, errori)
        except Exception as e:
            sys.stderr.write("eventi: %s\n" % _msg(e))
        REGISTRO.salva()
        if _storico["sporco"] and time.time() - _storico["t_scrittura"] > 30:
            salva_storico_se_serve()
        time.sleep(3)


# ---------------------------------------------------------------- composizione

ATTIVI = (3, 4, 5, 6)
MESSAGGI_FASE = {
    "warming up": u"Riscaldamento", "warming up.": u"Riscaldamento", "printing": u"In stampa",
    "printing.": u"In stampa", "cleaning": u"Pulizia testina", "cooling down": u"Raffreddamento",
    "sleep": u"Risparmio energetico", "sleep mode": u"Risparmio energetico", "ready": u"",
    "ready to print.": u"", "idle": u"", "processing": u"Elaborazione", "calibrating": u"Calibrazione",
    "paused": u"In pausa", "stopped": u"Ferma", "offline": u"Non in linea",
}


def velocita(chiave, pagine, totali):
    """Pagine al minuto e minuti alla fine, dall'avanzamento osservato."""
    if not pagine:
        return None, None
    adesso = time.time()
    v = STATO.velocita.get(chiave)
    if not v:
        STATO.velocita[chiave] = (adesso, pagine)
        return None, None
    dt = adesso - v[0]
    dp = pagine - v[1]
    if dt < 8 or dp <= 0:
        return None, None
    ppm = dp * 60.0 / dt
    eta = None
    if totali and totali > pagine:
        eta = (totali - pagine) / ppm
    return round(ppm, 1), (None if eta is None else round(eta, 1))


def fase(st, d, lavori_attivi):
    if st.get("raggiungibile") is False:
        return u""
    msg = (d.get("messaggio") or st.get("messaggio") or u"").strip()
    tradotto = MESSAGGI_FASE.get(msg.lower())
    if d.get("riscaldamento"):
        return u"Riscaldamento"
    in_stampa = [j for j in lavori_attivi if j["stato_codice"] == 5]
    if in_stampa:
        p = in_stampa[0].get("pagine")
        tot = in_stampa[0].get("pagine_totali")
        if p and tot and p >= tot:
            testo = u"Ultima pagina, %d di %d" % (tot, tot)
        else:
            testo = u"Stampa pagina %d" % (p + 1) if p else u"In stampa"
        if tradotto and tradotto not in (u"In stampa", u""):
            testo = tradotto + u" · " + testo
        return testo
    if tradotto is not None:
        return tradotto
    return msg if len(msg) < 80 else u""


def statistiche_oggi():
    oggi = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    stampe = pagine = 0
    with _lock_storico:
        for j in carica_storico().values():
            if j.get("fonte") == "stampante" and not j.get("remoto"):
                continue
            if (j.get("creato") or 0) >= oggi and j.get("stato_codice") == 9:
                stampe += 1
                pagine += j.get("pagine") or 0
    return stampe, pagine


_componi_cache = {}


def componi(leggero=False):
    c = _componi_cache.get(leggero)
    if c and time.time() - c[0] < 1.0:
        return c[1]
    r = _componi(leggero)
    _componi_cache[leggero] = (time.time(), r)
    return r


def _componi(leggero=False):
    with STATO.lock:
        cups = list(STATO.cups or [])
        lavori_cups = list(STATO.lavori_cups)
        rete = dict(STATO.rete)
        disp = dict(STATO.dispositivi)
        errori = list(STATO.errori)
        ultimo_cups = STATO.ultimo_cups
    adesso = time.time()
    stampanti = []
    for a in cups:
        nome = primo_val(a, "printer-name", "")
        dev = primo_val(a, "device-uri", "")
        st = {
            "coda": nome,
            "nome": primo_val(a, "printer-info") or nome,
            "modello": primo_val(a, "printer-make-and-model", ""),
            "luogo": primo_val(a, "printer-location", ""),
            "uri": dev,
            "connessione": connessione(dev),
            "stato": STATI_STAMPANTE.get(primo_val(a, "printer-state"), "sconosciuto"),
            "stato_codice": primo_val(a, "printer-state"),
            "messaggio": primo_val(a, "printer-state-message", ""),
            "motivi": traduci_motivi(a.get("printer-state-reasons")),
            "forniture": forniture_da_ipp(a),
            "vassoi": vassoi_da_ipp(a),
            "condivisa": bool(primo_val(a, "printer-is-shared")),
            "proto": "CUPS" if not dev.startswith("usb") else "USB",
            "agg": ultimo_cups,
        }
        r = rete.get(nome)
        if r:
            st["host"] = r.get("host")
            st["ip"] = r.get("ip")
            st["raggiungibile"] = bool(r.get("via"))
            st["proto"] = (r.get("via") or "CUPS").replace(" + SNMP", "")
            st["fonte"] = r.get("via") or "CUPS"
            if r.get("forniture"):
                st["forniture"] = r["forniture"]
            if r.get("vassoi"):
                st["vassoi"] = r["vassoi"]
            tot = (r.get("interni") or {}).get("pagine_totali") or ((r.get("snmp") or {}).get("pagine_totali"))
            if tot:
                st["pagine_totali"] = tot
            ad = r.get("attr")
            if ad:
                st["modello"] = st["modello"] or primo_val(ad, "printer-make-and-model", "")
        d = disp.get(nome) or {}
        if d.get("errore") and r and not r.get("via"):
            st["raggiungibile"] = False
        elif d and not d.get("errore"):
            st["raggiungibile"] = True
            st["lat"] = d.get("lat")
            st["agg"] = d.get("t")
        elif d.get("errore"):
            st["raggiungibile"] = False
        if st.get("raggiungibile") is False:
            st["agg"] = d.get("ultimo_ok")
        stato_disp = d.get("stato")
        if d.get("motivi") is not None:
            codici = set(m["codice"] for m in st["motivi"])
            st["motivi"] += [m for m in d["motivi"] if m["codice"] not in codici]
        elif r and r.get("attr"):
            codici = set(m["codice"] for m in st["motivi"])
            st["motivi"] += [m for m in traduci_motivi(r["attr"].get("printer-state-reasons"))
                             if m["codice"] not in codici]
        for f in st["forniture"]:
            f["basso"] = f.get("gruppo") == "inchiostro" and f.get("percentuale") is not None and \
                f["percentuale"] <= IMP["soglia"]

        miei = [j for j in lavori_cups if j.get("coda") == nome]
        dalla_stampante = d.get("lavori") or (r or {}).get("lavori") or []
        attivi = [dict(j) for j in miei if j["stato_codice"] in ATTIVI]
        for j in dalla_stampante:
            if j["stato_codice"] not in ATTIVI:
                continue
            gemello = [x for x in attivi if stesso_lavoro(x, j)]
            if gemello:
                if j.get("pagine"):
                    gemello[0]["pagine"] = j["pagine"]
                if j.get("pagine_totali"):
                    gemello[0]["pagine_totali"] = j["pagine_totali"]
                if j["stato_codice"] == 5:
                    gemello[0]["stato_codice"], gemello[0]["stato"] = 5, j["stato"]
                continue
            attivi.append(dict(j))
        for j in attivi:
            if j["stato_codice"] == 5:
                j["ppm"], j["eta"] = velocita(chiave_lavoro(j), j.get("pagine"), j.get("pagine_totali"))
            if j.get("via") == "mac":
                j["via_testo"] = u"tramite questo Mac" if j.get("remoto") else u"da questo Mac"
            else:
                j["via_testo"] = u"diretta Wi-Fi" if "Wi-Fi" in connessione(dev) or "Bonjour" in connessione(dev) else u"diretta"
        attivi.sort(key=lambda j: (j["stato_codice"] != 5, j.get("creato") or 0))
        recenti = []
        for j in miei + list(dalla_stampante):
            if j["stato_codice"] in ATTIVI:
                continue
            fine = j.get("finito") or 0
            if fine and adesso - fine < 1800:
                if not any(stesso_lavoro(j, x) and abs((x.get("finito") or 0) - fine) < 300 for x in recenti):
                    recenti.append(dict(j))
        recenti.sort(key=lambda j: -(j.get("finito") or 0))
        st["lavori_attivi"] = attivi
        st["recenti"] = recenti[:5]
        st["ultima"] = recenti[0].get("finito") if recenti else None
        st["stampa_diretta"] = (stato_disp == 4 and not any(j["stato_codice"] == 5 for j in attivi))
        st["riscaldamento"] = bool(d.get("riscaldamento"))
        st["in_uso"] = st.get("raggiungibile") is not False and (
            any(j["stato_codice"] == 5 for j in attivi) or stato_disp == 4 or
            (st["stato_codice"] == 4 and stato_disp is None))
        st["in_coda"] = len(attivi)
        st["fase"] = fase(st, d, attivi)
        st["icona"] = bool(icona_di(nome))
        sr = STORIA.leggi("st:" + nome) if st.get("host") else None
        st["rete_min"] = sr["minuti"] if sr else None
        # carta finita in un solo vassoio: se un altro vassoio ha ancora carta non e' un errore della
        # stampante, si segna in rosso solo quel vassoio (riga del vassoio) e resta un avviso
        vassoi = st.get("vassoi") or []
        vuoti = [v for v in vassoi if v.get("percentuale") == 0]
        pieni = [v for v in vassoi if v.get("percentuale") != 0]
        if len(vassoi) > 1 and pieni:
            nuovi = []
            for m in st["motivi"]:
                if re.sub(r"-(report|warning|error)$", "", m.get("codice") or "") in ("media-empty", "media-needed") \
                        and m["gravita"] == "errore":
                    m = dict(m)
                    m["gravita"] = "avviso"
                    m["testo"] = (u"carta finita in " + u", ".join(v.get("nome") or u"un vassoio" for v in vuoti)) if vuoti \
                        else m["testo"]
                nuovi.append(m)
            st["motivi"] = nuovi
        gravi = [m for m in st["motivi"] if m["gravita"] == "errore"]
        st["problema"] = bool(gravi) or st["stato_codice"] == 5 or st.get("raggiungibile") is False
        st["errore_testo"] = (gravi[0]["testo"] if gravi else (u"Non risponde" if st.get("raggiungibile") is False
                              else (u"Stampante ferma" if st["stato_codice"] == 5 else u"")))
        stampanti.append(st)

    # ordine fisso per nome: i riquadri non cambiano posto da soli
    stampanti.sort(key=lambda s: s["nome"].lower())
    if leggero:
        return {"stampanti": stampanti}
    locali = [j for j in lavori_cups if not j.get("remoto")]
    locali.sort(key=lambda j: (j["stato_codice"] not in ATTIVI, -(j.get("creato") or 0)))
    stampe_oggi, pagine_oggi = statistiche_oggi()
    return {
        "aggiornato": adesso,
        "agg_cups": ultimo_cups,
        "forniture_lette": STATO.ultima_forniture,
        "computer": socket.gethostname(),
        "stampanti": stampanti,
        "lavori_mac": locali,
        "lavori_remoti": storico_remoti(),
        "eventi": REGISTRO.elenco(limite=60),
        "nomi_visibili": stato_privacy_cups(),
        "condivise": [s["nome"] for s in stampanti if s["condivisa"]],
        "oggi": {"stampe": stampe_oggi, "pagine": pagine_oggi},
        "rete": riassunto_rete(),
        "imp": IMP,
        "versione": VERSIONE,
        "agg": AGG.stato() if AGG else None,
        "errori": errori,
        "in_corso": STATO.cups is None,
        "python": sys.version.split()[0],
        "finestra": MODALITA["finestra"],
    }


def scheda_stampante(coda):
    """Tutto quello che serve alla scheda di dettaglio di una stampante."""
    d = componi()
    st = [s for s in d["stampanti"] if s["coda"] == coda]
    if not st:
        return None
    st = st[0]
    with STATO.lock:
        r = dict(STATO.rete.get(coda) or {})
        cups = [a for a in (STATO.cups or []) if primo_val(a, "printer-name") == coda]
    interni = dict(r.get("interni") or {})
    a = cups[0] if cups else {}
    with _lock_storico:
        storia = [dict(v) for v in carica_storico().values() if v.get("coda") == coda and
                  not (v.get("fonte") == "stampante" and not v.get("remoto"))]
    storia.sort(key=lambda j: -(j.get("creato") or 0))
    stampe = []
    for j in storia[:400]:
        if j.get("via") == "diretta":
            via = u"diretta Wi-Fi"
        else:
            via = u"tramite questo Mac" if j.get("remoto") else u"da questo Mac"
        dur = None
        if j.get("finito") and j.get("creato") and j["finito"] > j["creato"]:
            dur = int(j["finito"] - j["creato"])
        stampe.append({"id": j.get("id"), "t": j.get("creato"), "doc": j.get("documento"),
                       "utente": j.get("utente"), "pc": j.get("computer") if j.get("remoto") else u"questo Mac",
                       "via": via, "pag": j.get("pagine"), "stato": j.get("stato"),
                       "stato_codice": j.get("stato_codice"), "durata": dur, "kb": j.get("kb")})
    ip = r.get("ip") or st.get("ip")
    info = [
        [u"Modello", st.get("modello") or u"non comunicato"],
        [u"Posizione", st.get("luogo") or u"non indicata"],
        [u"Collegamento", st.get("connessione")],
        [u"Indirizzo IP", ip or (u"non in rete" if not st.get("host") else st.get("host"))],
        [u"Indirizzo MAC", r.get("mac") or u"non comunicato"],
        [u"Coda sul Mac", coda],
        [u"Driver", primo_val(a, "printer-make-and-model") or u"non comunicato"],
        [u"Firmware", primo_val(r.get("attr") or {}, "printer-firmware-string-version") or u"non comunicato"],
        [u"Carta supportata", interni.get("carta") or u"non comunicata"],
        [u"Fronte e retro", u"sì" if interni.get("fronte_retro") else u"non comunicato"],
        [u"Condivisa con gli altri Mac", u"sì" if st.get("condivisa") else u"no"],
        [u"Pagine stampate in totale", st.get("pagine_totali") or interni.get("pagine_totali") or u"non comunicato"],
    ]
    contatori = []
    for k, nome in (("pagine_totali", u"Pagine totali"), ("pagine_colore", u"A colori"),
                    ("pagine_bn", u"Bianco e nero"), ("fogli_totali", u"Fogli usati")):
        if interni.get(k):
            contatori.append([nome, interni[k]])
    for f in st["forniture"]:
        if f.get("gruppo") == "altro" and f.get("percentuale") is not None:
            contatori.append([f["nome"] + u", durata residua", u"%d%%" % f["percentuale"]])
    parti = [[c[0], c[1]] for c in interni.get("coperchi") or []] + \
            [[u[0], u[1]] for u in interni.get("uscite") or []]
    for v in st.get("vassoi") or []:
        if v.get("percentuale") == 0:
            testo = u"vuoto"
        elif v.get("percentuale") is not None:
            testo = u"carta al %d%%" % v["percentuale"]
        else:
            testo = v.get("nota") or u""
        parti.append([v["nome"] + (u" · " + v["carta"] if v.get("carta") else u""), testo])
    dentro = {
        "display": interni.get("display") or (st.get("messaggio") or u""),
        "fase": st.get("fase") or (st.get("errore_testo") if st.get("problema") else u"In attesa di lavori"),
        "temperatura": interni.get("temperatura") or u"non comunicata da questa stampante",
        "acceso": durata(interni.get("acceso_sec")) or u"non comunicato",
        "serie": interni.get("serie") or u"non comunicato",
        "contatori": contatori,
        "parti": parti,
        "avvisi": interni.get("avvisi") or [],
        "snmp": bool(interni.get("snmp")),
    }
    rete_st = None
    if st.get("host"):
        rete_st = {"storia": STORIA.leggi("st:" + coda), "ip": ip, "mac": r.get("mac"),
                   "via": u"Wi-Fi" if "Bonjour" in st.get("connessione", "") or "Wi-Fi" in st.get("connessione", "") else st.get("connessione"),
                   "proto": st.get("proto"), "host": st.get("host"), "ogni": IMP["freq"],
                   "eventi": [e for e in REGISTRO.elenco(coda, 400) if e.get("tipo") == "rete"][:20]}
    return {"stampante": st, "info": info, "stampe": stampe, "eventi": REGISTRO.elenco(coda, 200), "rete": rete_st,
            "coda": st["lavori_attivi"], "recenti": st["recenti"],
            "dentro": dentro, "aggiornato": time.time()}


def conta_attivi():
    try:
        d = componi(leggero=True)
    except Exception:
        return 0, False
    n = sum(len([j for j in s["lavori_attivi"] if j["stato_codice"] == 5]) + (1 if s["stampa_diretta"] else 0)
            for s in d["stampanti"])
    problema = any(s["problema"] for s in d["stampanti"])
    return n, problema


def stampa_in_corso():
    try:
        return any(s["in_uso"] for s in componi(leggero=True)["stampanti"])
    except Exception:
        return False


# ---------------------------------------------------------------- server web

CARTELLA = os.path.dirname(os.path.abspath(__file__))
MODALITA = {"prima_di_uscire": lambda: (REGISTRO.salva(), salva_storico_se_serve()), "finestra": False, "mostra": None, "sveglia": None, "suono": None, "salvaschermo": None,
            "tutto_schermo": None}


AGG = None


def occupato():
    try:
        return stampa_in_corso() or conta_attivi()[0] > 0
    except Exception:
        return True


FILE_ACCESSI = os.path.join(cartella_dati(), "accessi.json")
ACCESSI = {"ip": []}   # [{"ip": "192.168.1.20", "nome": "Mac di Laura"}]


def carica_accessi():
    try:
        with open(FILE_ACCESSI, "rb") as f:
            d = json.loads(to_text(f.read()))
        ACCESSI["ip"] = [x for x in d.get("ip", []) if isinstance(x, dict) and x.get("ip")]
    except Exception:
        pass


def salva_accessi():
    try:
        with open(FILE_ACCESSI, "wb") as f:
            f.write(to_bytes(json.dumps(ACCESSI)))
    except Exception:
        pass


def ip_valido(ip):
    try:
        socket.inet_aton(ip)
        return ip.count(".") == 3
    except Exception:
        return False


MAX_ACCESSI = 50


def ip_autorizzato(ip):
    if not IMP.get("rete_ip"):
        return False
    return ip in [x["ip"] for x in ACCESSI["ip"]]


carica_accessi()
SERVER_RETE = {"srv": None, "errore": ""}


def accendi_server_rete(acceso):
    """Apre (o chiude) il monitor ai computer autorizzati della rete sulla porta 47632."""
    s = SERVER_RETE["srv"]
    if acceso and s is None:
        try:
            srv = Server(("0.0.0.0", PORTA_RETE), Gestore)
            SERVER_RETE["srv"], SERVER_RETE["errore"] = srv, ""
            avvia_thread(srv.serve_forever)
        except Exception as e:
            SERVER_RETE["errore"] = _msg(e)
    elif not acceso and s is not None:
        SERVER_RETE["srv"] = None
        threading.Thread(target=lambda: (s.shutdown(), s.server_close())).start()


def ip_di_questo_mac():
    try:
        return (RETE.get("mac") or {}).get("ip") or ""
    except Exception:
        return ""


def dati_accessi():
    return {"attivo": bool(IMP.get("rete_ip")), "acceso": SERVER_RETE["srv"] is not None,
            "errore": SERVER_RETE["errore"], "posti": MAX_ACCESSI, "elenco": ACCESSI["ip"],
            "indirizzo": ("http://%s:%d/" % (ip_di_questo_mac(), PORTA_RETE)) if ip_di_questo_mac() else ""}


# percorsi che un computer autorizzato puo' aprire (solo lettura)
PERCORSI_REMOTI = ("/", "/index.html", "/api/ping", "/api/stato", "/api/lingue", "/api/stampante", "/api/icona",
                   "/api/caratteristiche", "/api/rete", "/api/storico.csv", "/api/info")

PAGINA_NEGATA = u"""<!DOCTYPE html><html lang="it"><meta charset="utf-8"><title>Monitor Stampanti</title>
<body style="font:17px/1.5 -apple-system,Helvetica,Arial,sans-serif;background:#F3EEE4;color:#141414;display:grid;place-items:center;height:100vh;margin:0">
<div style="max-width:30em;padding:24px"><h1 style="font-size:22px;font-weight:600">Questo computer non \u00e8 autorizzato</h1>
<p>Il monitor delle stampanti si apre dalla rete solo sui computer aggiunti in Impostazioni, Accesso dalla rete, sul Mac che fa da server di stampa.</p>
<p style="color:#7A7166">Indirizzo di questo computer: %s</p>
<p style="color:#7A7166;font-size:14px">Monitor Stampanti \u00a9 2026 Francesco Bondi \u00b7 Ricordi Appesi</p></div></body></html>"""


def pagina_negata(ip):
    T = lingue.t
    h = PAGINA_NEGATA.replace(u'lang="it"', u'lang="%s"' % lingue.attiva())
    for frase in (u"Questo computer non \u00e8 autorizzato",
                  u"Il monitor delle stampanti si apre dalla rete solo sui computer aggiunti in Impostazioni, "
                  u"Accesso dalla rete, sul Mac che fa da server di stampa."):
        h = h.replace(frase, T(frase))
    return h.replace(u"Indirizzo di questo computer: %s", T(u"Indirizzo di questo computer: %s") % ip)


def percorso_app():
    p = CARTELLA
    for _ in range(3):
        if p.endswith(".app"):
            return p
        p = os.path.dirname(p)
    return None


def apri_coda_mac(coda):
    """Apre la finestra della coda di stampa di macOS per questa stampante (~/Library/Printers/<nome>.app)."""
    nome = NOMI.get(coda, coda)
    cartella = os.path.expanduser("~/Library/Printers")
    candidati = []
    try:
        for f in os.listdir(cartella):
            if f.endswith(".app"):
                candidati.append(f[:-4])
    except OSError:
        pass
    def norm(x):
        return re.sub(r"[^a-z0-9]", "", to_text(x).lower())
    scelta = None
    for c in candidati:
        if norm(c) in (norm(nome), norm(coda)):
            scelta = c
            break
    if not scelta:
        for c in candidati:
            if norm(nome) and (norm(nome) in norm(c) or norm(c) in norm(nome)):
                scelta = c
                break
    try:
        if scelta:
            subprocess.call(["open", os.path.join(cartella, scelta + ".app")])
            return True
        # nessuna app della coda: apro le preferenze Stampanti e scanner
        subprocess.call(["open", "x-apple.systempreferences:com.apple.preference.printfax"])
    except OSError:
        pass
    return False


def apri_esterno(url):
    try:
        subprocess.call(["open", url])
    except OSError:
        print("Apri %s nel browser" % url)


TIPI = {".html": "text/html; charset=utf-8", ".woff2": "font/woff2", ".woff": "font/woff",
        ".png": "image/png", ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8"}


class Gestore(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _invia(self, codice, corpo, tipo, extra=None):
        corpo = to_bytes(corpo)
        self.send_response(codice)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(corpo)

    def _file(self, nome):
        p = os.path.join(CARTELLA, nome)
        if not os.path.isfile(p):
            return self._invia(404, "non trovato", "text/plain")
        with open(p, "rb") as f:
            self._invia(200, f.read(), TIPI.get(os.path.splitext(nome)[1], "application/octet-stream"),
                        {"Cache-Control": "max-age=86400"} if nome.startswith("font/") else None)

    def _remoto(self):
        return self.client_address[0] not in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def do_GET(self):
        parti = self.path.split("?", 1)
        percorso = parti[0]
        query = urlparse.parse_qs(parti[1]) if len(parti) > 1 else {}
        q = dict((k, v[0]) for k, v in query.items())
        if self._remoto():
            ip = self.client_address[0].replace("::ffff:", "")
            if not ip_autorizzato(ip):
                return self._invia(403, pagina_negata(ip), "text/html; charset=utf-8")
            if not (percorso in PERCORSI_REMOTI or (percorso.startswith("/font/") and ".." not in percorso)):
                return self._invia(403, json.dumps({"errore": "solo lettura"}), "application/json")
            try:
                if percorso == "/api/stato":
                    d = dict(componi())
                    d["remoto"] = True
                    d["finestra"] = False
                    d["lingua"] = lingue.attiva()
                    return self._invia(200, json.dumps(d), "application/json; charset=utf-8")
                return self._instrada(percorso, q)
            except Exception as e:
                sys.stderr.write("errore remoto su %s: %s\n" % (percorso, _msg(e)))
                return self._invia(500, json.dumps({"errore": "interno"}), "application/json")
        STATO.ultimo_ping = time.time()
        try:
            self._instrada(percorso, q)
        except Exception as e:
            sys.stderr.write("errore su %s: %s\n" % (percorso, _msg(e)))
            try:
                self._invia(500, json.dumps({"errore": _msg(e)}), "application/json")
            except Exception:
                pass

    def _instrada(self, percorso, q):
        if percorso in ("/", "/index.html"):
            self._file("pagina.html")
        elif percorso.startswith("/font/") and ".." not in percorso:
            self._file(percorso.lstrip("/"))
        elif percorso == "/api/ping":
            self._invia(200, FIRMA, "text/plain")
        elif percorso == "/api/stato":
            d = componi()
            d["lingua"] = lingue.attiva()
            self._invia(200, json.dumps(d), "application/json; charset=utf-8")
        elif percorso == "/api/lingue":
            self._file("lingue.json")
        elif percorso == "/api/stampante":
            s = scheda_stampante(q.get("coda", ""))
            if s is None:
                self._invia(404, json.dumps({"errore": "stampante non trovata"}), "application/json")
            else:
                self._invia(200, json.dumps(s), "application/json; charset=utf-8")
        elif percorso == "/api/impostazioni":
            if q:
                salva_imp(q)
            self._invia(200, json.dumps(IMP), "application/json")
        elif percorso == "/api/orologio":
            st = componi(leggero=True)["stampanti"]
            uso = [x["nome"] for x in st if x["in_uso"]]
            prob = [x["nome"] for x in st if x["problema"]]
            if uso:
                info = u" · ".join(lingue.t(u"%s sta stampando") % n for n in uso)
            else:
                info = lingue.n(u"Nessuna stampa in corso · %d stampante", u"Nessuna stampa in corso · %d stampanti", len(st))
            if prob:
                info += u" · " + lingue.t(u"%s da controllare") % u", ".join(prob)
            self._invia(200, json.dumps({"sec": IMP["sec"], "info": info, "uso": bool(uso), "problema": bool(prob)}),
                        "application/json; charset=utf-8")
        elif percorso == "/api/icona":
            pth = icona_di(q.get("coda", ""))
            if pth:
                with open(pth, "rb") as fh:
                    self._invia(200, fh.read(), "image/png")
            else:
                self._invia(404, "nessuna icona", "text/plain")
        elif percorso == "/api/preferenze":
            coda = q.get("coda", "")
            esito = PREF.apri_preferenze(NOMI.get(coda, coda) if coda else "", con_opzioni=bool(coda))
            self._invia(200, json.dumps({"esito": esito}), "application/json")
        elif percorso == "/api/permesso":
            PREF.apri_permesso_accessibilita()
            self._invia(200, "ok", "text/plain")
        elif percorso == "/api/caratteristiche":
            self._invia(200, json.dumps(caratteristiche(q.get("coda", ""))), "application/json; charset=utf-8")
        elif percorso == "/api/rete":
            self._invia(200, json.dumps(dati_rete()), "application/json; charset=utf-8")
        elif percorso == "/api/info":
            self._invia(200, json.dumps({"versione": VERSIONE, "copyright": COPYRIGHT,
                                         "autore": "Francesco Bondi", "studio": "Ricordi Appesi",
                                         "siti": ["https://ricordiappesi.com", "https://francescobondi.net"],
                                         "instagram": "@ricordiappesi_",
                                         "github": "https://github.com/francescobondii/monitor-stampanti"}),
                        "application/json; charset=utf-8")
        elif percorso == "/api/sostieni":
            apri_esterno("https://github.com/sponsors/francescobondii")
            self._invia(200, "ok", "text/plain")
        elif percorso == "/api/aggiornamento":
            azione = q.get("azione", "")
            if azione == "controlla" and AGG:
                AGG.controlla()
            elif azione == "installa" and AGG:
                threading.Thread(target=AGG.installa).start()
            elif azione == "pagina":
                apri_esterno("https://github.com/francescobondii/monitor-stampanti/releases")
            self._invia(200, json.dumps(AGG.stato() if AGG else {}), "application/json; charset=utf-8")
        elif percorso == "/api/accessi":
            azione = q.get("azione", "")
            if azione == "attiva":
                IMP["rete_ip"] = q.get("valore") == "1"
                salva_imp({})
                accendi_server_rete(IMP["rete_ip"])
            elif azione == "aggiungi":
                ip = q.get("ip", "").strip()
                if ip_valido(ip) and ip not in [x["ip"] for x in ACCESSI["ip"]] and len(ACCESSI["ip"]) < MAX_ACCESSI:
                    ACCESSI["ip"].append({"ip": ip, "nome": q.get("nome", "").strip()[:40]})
                    salva_accessi()
            elif azione == "togli":
                ACCESSI["ip"] = [x for x in ACCESSI["ip"] if x["ip"] != q.get("ip")]
                salva_accessi()
            self._invia(200, json.dumps(dati_accessi()), "application/json; charset=utf-8")
        elif percorso == "/api/prova_schermo":
            def prova():
                time.sleep(1)
                RETE_MOD.spegni_schermo()
                time.sleep(10)
                RETE_MOD.riaccendi_schermo(IMP["ss_mac"])
                REGISTRO.aggiungi(None, "info", u"prova: comando di riaccensione dello schermo inviato")
            threading.Thread(target=prova).start()
            self._invia(200, "ok", "text/plain")
        elif percorso == "/api/tutto_schermo":
            if MODALITA.get("tutto_schermo"):
                MODALITA["tutto_schermo"]()
            self._invia(200, json.dumps({"ok": bool(MODALITA.get("tutto_schermo"))}), "application/json")
        elif percorso == "/api/salvaschermo":
            if MODALITA.get("salvaschermo"):
                MODALITA["salvaschermo"](q.get("on") == "1")
            self._invia(200, "ok", "text/plain")
        elif percorso == "/api/aggiorna":
            STATO.agg_forniture.set()
            self._invia(200, "ok", "text/plain")
        elif percorso == "/api/mostra":
            if MODALITA["mostra"]:
                MODALITA["mostra"]()
            else:
                apri_esterno("http://127.0.0.1:%d/" % self.server.server_address[1])
            self._invia(200, "ok", "text/plain")
        elif percorso == "/api/coda_mac":
            ok = apri_coda_mac(q.get("coda", ""))
            self._invia(200, json.dumps({"ok": ok}), "application/json")
        elif percorso == "/api/apri":
            u = q.get("u", "")
            if u.startswith("http://") or u.startswith("https://"):
                apri_esterno(u)
            self._invia(200, "ok", "text/plain")
        elif percorso in ("/api/sblocca", "/api/ripristina"):
            ok, msg = esegui_come_admin("sblocca.sh" if percorso == "/api/sblocca" else "ripristina.sh")
            self._invia(200, json.dumps({"ok": ok, "messaggio": msg}), "application/json")
        elif percorso == "/api/storico.csv":
            T = lingue.t
            righe = [u";".join(T(x) for x in (u"Data invio", u"Data fine", u"Computer", u"Utente", u"Documento",
                                               u"Stampante", u"Passata da", u"Stato", u"Pagine"))]
            for j in storico_remoti():
                def dt(t):
                    return time.strftime("%d/%m/%Y %H:%M", time.localtime(t)) if t else u""
                campi = [dt(j.get("creato")), dt(j.get("finito")), j.get("computer") or T(u"(nascosto)"),
                         j.get("utente") or u"", T(j.get("documento") or u"(senza nome)") if (j.get("documento") or u"(senza nome)") == u"(senza nome)" else j.get("documento"), NOMI.get(j.get("coda"), j.get("coda") or u""),
                         T(u"direttamente alla stampante" if j.get("via") == "diretta" else u"questo Mac"),
                         T(j.get("stato") or u""), text_type(j.get("pagine") or u"")]
                righe.append(u";".join(u'"%s"' % text_type(c).replace(u'"', u'""') for c in campi))
            self._invia(200, u"﻿" + u"\r\n".join(righe), "text/csv; charset=utf-8",
                        {"Content-Disposition": 'attachment; filename="stampe-altri-computer.csv"'})
        elif percorso == "/api/esci":
            self._invia(200, "ciao", "text/plain")
            REGISTRO.salva()
            salva_storico_se_serve()
            threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0))).start()
        else:
            self._invia(404, "non trovato", "text/plain")


class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def sorveglia_chiusura():
    # Solo in modalita' browser: se la pagina e' chiusa da 2 minuti l'app si spegne.
    while True:
        time.sleep(15)
        if time.time() - STATO.ultimo_ping > 120:
            REGISTRO.salva()
            salva_storico_se_serve()
            os._exit(0)


def chiedi_a_istanza(porta, percorso):
    try:
        c = http_client.HTTPConnection("127.0.0.1", porta, timeout=2)
        c.request("GET", percorso)
        r = to_text(c.getresponse().read())
        c.close()
        return r
    except Exception:
        return None


def avvia_thread(*funzioni):
    for fn in funzioni:
        t = threading.Thread(target=fn)
        t.daemon = True
        t.start()


def main():
    porta = int(os.environ.get("MONITOR_PORTA", PORTA))
    nascosto = "--nascosto" in sys.argv
    browser = "--browser" in sys.argv
    risposta = chiedi_a_istanza(porta, "/api/ping")
    if risposta == FIRMA:
        # gia' aperto: porta in primo piano la finestra esistente
        if not nascosto:
            chiedi_a_istanza(porta, "/api/mostra")
        return
    if risposta and risposta.startswith("monitor-stampanti-"):
        # e' ancora aperta una versione precedente: la chiudo
        chiedi_a_istanza(porta, "/api/esci")
        time.sleep(1.5)
    srv = Server(("127.0.0.1", porta), Gestore)
    SVEGLIO.imposta(IMP["sveglio"])
    avvia_thread(srv.serve_forever, ciclo_cups, ciclo_dispositivi, ciclo_forniture, ciclo_eventi, ciclo_rete)
    global AGG
    AGG = AGG_MOD.Aggiornatore(VERSIONE, percorso_app(), cartella_dati(), MODALITA["prima_di_uscire"], occupato)
    avvia_thread(lambda: AGG.ciclo(lambda: IMP.get("agg_auto", True)))
    if IMP.get("rete_ip"):
        accendi_server_rete(True)
    url = "http://127.0.0.1:%d/" % porta

    finestra = None
    if not browser:
        try:
            import finestra  # richiede PyObjC, presente nel Python di sistema di macOS
        except Exception as e:
            sys.stderr.write("Finestra non disponibile, uso il browser: %s\n" % _msg(e))
            finestra = None
    if finestra is not None:
        MODALITA["finestra"] = True
        finestra.avvia(url, conta_attivi, MODALITA, percorso_app(), nascosto, IMP, stampa_in_corso)
        return
    if "--senza-browser" not in sys.argv:
        apri_esterno(url)
        avvia_thread(sorveglia_chiusura)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()

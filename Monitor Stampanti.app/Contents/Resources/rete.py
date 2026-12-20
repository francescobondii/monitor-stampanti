# -*- coding: utf-8 -*-
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
"""
Monitor Stampanti - rete e risveglio dello schermo.

- Stato di questo Mac in rete: Wi-Fi (nome, segnale, canale, velocita'), indirizzo, router, internet, DNS.
- Risposta di stampanti e computer, con una storia minuto per minuto (30 minuti) e ora per ora (24 ore).
- Computer della rete: quelli da cui arrivano stampe piu' quelli trovati con Bonjour.
- Risveglio dello schermo, chiusura del salvaschermo di macOS e Mac sempre acceso (niente stop).

Funziona con Python 2.7 (quello di sistema su macOS 10.13-10.15) e con Python 3.
"""
from __future__ import print_function

import os
import re
import socket
import subprocess
import sys
import threading
import time

AIRPORT = "/System/Library/PrivateFrameworks/Apple80211.framework/Versions/Current/Resources/airport"
LENTO_MS = 150


def _testo(b):
    if b is None:
        return u""
    if isinstance(b, bytes):
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            return b.decode("latin-1")
    return b


def comando(args, timeout=5):
    try:
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError:
        return u""
    t = threading.Timer(timeout, p.kill)
    t.start()
    try:
        out = p.communicate()[0]
    finally:
        t.cancel()
    return _testo(out)


# ---------------------------------------------------------------- misure

def ping(host, attesa=1):
    """Millisecondi di risposta al ping, o None."""
    opz = "-t" if sys.platform == "darwin" else "-W"   # su macOS -t e' l'attesa in secondi
    out = comando(["ping", "-c", "1", opz, str(attesa), "-n", host], timeout=attesa + 2)
    m = re.search(r"time[=<]([\d.]+) ?ms", out)
    if m:
        return max(1, int(round(float(m.group(1)))))
    m = re.search(r"round-trip[^=]*= [\d.]+/([\d.]+)/", out)
    if m:
        return max(1, int(round(float(m.group(1)))))
    return None


def tcp_ms(host, porta, attesa=1.5, rifiutata_ok=True):
    """Millisecondi per aprire una connessione TCP (anche 'rifiutata' vuol dire che il computer risponde)."""
    inizio = time.time()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(attesa)
    try:
        s.connect((host, porta))
        ok = True
    except socket.timeout:
        ok = False
    except socket.error as e:
        # connessione rifiutata: il computer c'e', la porta no
        ok = rifiutata_ok and getattr(e, "errno", None) in (61, 111)
    except Exception:
        ok = False
    finally:
        try:
            s.close()
        except Exception:
            pass
    return max(1, int(round((time.time() - inizio) * 1000))) if ok else None


def raggiungi(host, porte=(445, 548, 62078)):
    """Il ping prima; se il computer blocca il ping (Windows) prova qualche porta comune."""
    ms = ping(host)
    if ms is not None:
        return ms
    for p in porte:
        ms = tcp_ms(host, p, 0.8)
        if ms is not None:
            return ms
    return None


# ---------------------------------------------------------------- questo Mac

def porta_wifi():
    out = comando(["networksetup", "-listallhardwareports"])
    m = re.search(r"Hardware Port: (?:Wi-Fi|AirPort)\s*\nDevice: (\S+)", out)
    return m.group(1) if m else None


def info_mac():
    info = {"ip": None, "router": None, "interfaccia": None, "wifi": None, "collegato": False, "via": None}
    out = comando(["route", "-n", "get", "default"])
    m = re.search(r"gateway: (\S+)", out)
    if m:
        info["router"] = m.group(1)
    m = re.search(r"interface: (\S+)", out)
    if m:
        info["interfaccia"] = m.group(1)
    if info["interfaccia"]:
        ip = comando(["ipconfig", "getifaddr", info["interfaccia"]]).strip()
        info["ip"] = ip or None
    wifi_dev = porta_wifi()
    if info["interfaccia"] and wifi_dev and info["interfaccia"] == wifi_dev:
        info["via"] = "Wi-Fi"
        if os.path.exists(AIRPORT):
            a = comando([AIRPORT, "-I"])
            def campo(n):
                mm = re.search(r"^\s*%s: (.*)$" % re.escape(n), a, re.M)
                return mm.group(1).strip() if mm else None
            rssi = campo("agrCtlRSSI")
            info["wifi"] = {"nome": campo("SSID"), "rssi": int(rssi) if rssi and re.match(r"-?\d+$", rssi) else None,
                            "rumore": campo("agrCtlNoise"), "canale": campo("channel"), "velocita": campo("lastTxRate")}
    elif info["interfaccia"]:
        info["via"] = "cavo di rete" if info["interfaccia"].startswith("en") else info["interfaccia"]
    info["collegato"] = bool(info["ip"])
    return info


def qualita_segnale(rssi):
    if rssi is None:
        return None
    if rssi > -60:
        return u"ottimo"
    if rssi > -67:
        return u"buono"
    if rssi > -75:
        return u"debole"
    return u"scarso"


def misura_internet():
    """Tempo per raggiungere due server pubblici (prende il migliore) e verifica dei nomi (DNS)."""
    tempi = [t for t in (tcp_ms("1.1.1.1", 443), tcp_ms("8.8.8.8", 53)) if t is not None]
    dns = True
    try:
        socket.gethostbyname("www.apple.com")
    except Exception:
        dns = False
    return (min(tempi) if tempi else None), dns


# ---------------------------------------------------------------- computer in rete (Bonjour)

def scopri_computer(secondi=2):
    """Nomi dei dispositivi annunciati con Bonjour (Mac, iPad, iPhone)."""
    nomi = {}
    for tipo in ("_device-info._tcp", "_smb._tcp"):
        out = comando(["dns-sd", "-B", tipo, "local."], timeout=secondi)
        for riga in out.splitlines():
            m = re.search(r"\sAdd\s+\d+\s+\d+\s+\S+\s+\S+\s+(.+)$", riga)
            if m:
                nome = m.group(1).strip()
                nomi.setdefault(nome, tipo)
    return nomi


def tipo_da_nome(nome, servizio=None):
    n = (nome or u"").lower()
    for chiave, tipo in (("ipad", u"iPad"), ("iphone", u"iPhone"), ("macbook", u"MacBook"), ("imac", u"iMac"),
                         ("mac-mini", u"Mac mini"), ("macmini", u"Mac mini"), ("mac mini", u"Mac mini"),
                         ("desktop-", u"Windows"), ("pc", u"Windows"), ("laptop", u"Windows")):
        if chiave in n:
            return tipo
    if servizio == "_smb._tcp":
        return u"computer"
    return u"Mac" if servizio in ("_afpovertcp._tcp", "_rfb._tcp", "_device-info._tcp") else u"computer"


def risolvi(nome):
    for candidato in (nome, nome.replace(" ", "-") + ".local", nome + ".local"):
        try:
            return socket.gethostbyname(candidato)
        except Exception:
            continue
    return None


# ---------------------------------------------------------------- storia per minuto e per ora

class Storia(object):
    """Per ogni chiave (stampante, computer, router, internet) tiene lo stato minuto per minuto."""

    def __init__(self):
        self.lock = threading.Lock()
        self.dati = {}

    def segna(self, chiave, ms):
        adesso = time.time()
        minuto = int(adesso // 60)
        ora = int(adesso // 3600)
        stato = "no" if ms is None else ("lento" if ms > LENTO_MS else "ok")
        peso = {"ok": 0, "lento": 1, "no": 2}
        with self.lock:
            d = self.dati.setdefault(chiave, {"min": [], "ore": [], "lat": [], "conti": []})
            if d["min"] and d["min"][-1][0] == minuto:
                vecchio = d["min"][-1]
                d["min"][-1] = (minuto, stato if peso[stato] > peso[vecchio[1]] else vecchio[1])
            else:
                d["min"].append((minuto, stato))
                d["min"] = d["min"][-30:]
            if d["ore"] and d["ore"][-1][0] == ora:
                vecchio = d["ore"][-1]
                d["ore"][-1] = (ora, stato if peso[stato] > peso[vecchio[1]] else vecchio[1])
            else:
                d["ore"].append((ora, stato))
                d["ore"] = d["ore"][-24:]
            if ms is not None:
                if d["lat"] and d["lat"][-1][0] == minuto:
                    m0, somma, n = d["lat"][-1]
                    d["lat"][-1] = (m0, somma + ms, n + 1)
                else:
                    d["lat"].append((minuto, ms, 1))
                    d["lat"] = d["lat"][-30:]
            # prove e risposte mancate per minuto, per perdita (30 min) e disponibilita' (24 ore)
            if d["conti"] and d["conti"][-1][0] == minuto:
                m0, pr, pe = d["conti"][-1]
                d["conti"][-1] = (m0, pr + 1, pe + (1 if ms is None else 0))
            else:
                d["conti"].append((minuto, 1, 1 if ms is None else 0))
                d["conti"] = [c for c in d["conti"] if c[0] > minuto - 1440]
            d["ultimo"] = ms
            d["quando"] = adesso

    def leggi(self, chiave):
        adesso = time.time()
        minuto = int(adesso // 60)
        ora = int(adesso // 3600)
        with self.lock:
            d = self.dati.get(chiave)
            if not d:
                return None
            per_min = dict(d["min"])
            per_ora = dict(d["ore"])
            lat = [(m, s, n) for m, s, n in d["lat"]]
            conti = list(d["conti"])
            ultimo = d.get("ultimo")
        # trattini: "" se non misurato in quel minuto
        minuti = [per_min.get(m, "") for m in range(minuto - 29, minuto + 1)]
        ore = [per_ora.get(o, "") for o in range(ora - 23, ora + 1)]
        medie = [int(round(float(s) / n)) for m, s, n in lat]
        ult30 = [c for c in conti if c[0] > minuto - 30]
        prove30, perse30 = sum(c[1] for c in ult30), sum(c[2] for c in ult30)
        prove24, perse24 = sum(c[1] for c in conti), sum(c[2] for c in conti)
        disponibile = int(round(100.0 * (prove24 - perse24) / prove24)) if prove24 else None
        return {
            "minuti": minuti, "ore": ore, "lat": medie, "adesso": ultimo,
            "media": int(round(sum(medie) / float(len(medie)))) if medie else None,
            "min": min(medie) if medie else None, "max": max(medie) if medie else None,
            "perdita": int(round(100.0 * perse30 / prove30)) if prove30 else 0,
            "disponibile": disponibile, "lente": len([x for x in minuti if x == "lento"]),
        }


# ---------------------------------------------------------------- schermo e stop

_assert_id = []


def dichiara_attivita():
    """Come un movimento del mouse: macOS riaccende il monitor (IOPMAssertionDeclareUserActivity)."""
    try:
        import ctypes
        import ctypes.util
        iokit = ctypes.cdll.LoadLibrary(ctypes.util.find_library("IOKit"))
        cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        cf.CFStringCreateWithCString.restype = ctypes.c_void_p
        cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
        nome = cf.CFStringCreateWithCString(None, b"Monitor Stampanti: nuova stampa", 0x08000100)
        ident = ctypes.c_uint32(0)
        iokit.IOPMAssertionDeclareUserActivity.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint32)]
        r = iokit.IOPMAssertionDeclareUserActivity(nome, 0, ctypes.byref(ident))
        if r == 0:
            iokit.IOPMAssertionRelease.argtypes = [ctypes.c_uint32]
            threading.Timer(15, lambda: iokit.IOPMAssertionRelease(ident.value)).start()
            return True
    except Exception:
        pass
    return False


def salvaschermo_attivo():
    return bool(comando(["pgrep", "-x", "ScreenSaverEngine"]).strip())


def riaccendi_schermo(chiudi_salvaschermo=True):
    """Riaccende il monitor e, se richiesto, chiude il salvaschermo di macOS."""
    fatto = dichiara_attivita()
    try:
        subprocess.Popen(["/usr/bin/caffeinate", "-u", "-t", "10"])
    except OSError:
        pass
    if chiudi_salvaschermo and salvaschermo_attivo():
        comando(["killall", "ScreenSaverEngine"])
    return fatto


def spegni_schermo():
    comando(["pmset", "displaysleepnow"])


class Sveglio(object):
    """Impedisce lo stop del Mac finche' il programma e' acceso (lo schermo puo' spegnersi lo stesso)."""

    def __init__(self):
        self.proc = None

    def imposta(self, attivo):
        if attivo and (self.proc is None or self.proc.poll() is not None):
            try:
                self.proc = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-s", "-w", str(os.getpid())])
            except OSError:
                self.proc = None
        elif not attivo and self.proc is not None:
            try:
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None

    def attivo(self):
        return self.proc is not None and self.proc.poll() is None

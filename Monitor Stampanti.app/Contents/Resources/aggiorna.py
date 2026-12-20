# -*- coding: utf-8 -*-
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
"""Aggiornamenti da GitHub.

Ogni versione pubblicata su github.com/francescobondii/monitor-stampanti ha un manifesto
firmato da Francesco Bondi con l'impronta SHA-256 di ogni file dell'app. Il programma
scarica la versione, controlla la firma e ogni impronta, e solo allora sostituisce l'app
e si riavvia. Un file cambiato anche di un byte blocca l'aggiornamento.
"""
from __future__ import print_function

import json
import os
import subprocess
import tempfile
import threading
import time
import zipfile

import firme

REPO = "francescobondii/monitor-stampanti"
NOME_APP = "Monitor Stampanti.app"
CONTROLLO_OGNI = 6 * 3600


def numeri(v):
    out = []
    for p in str(v).lstrip("vV").split("."):
        try:
            out.append(int(p))
        except ValueError:
            out.append(0)
    while len(out) < 3:
        out.append(0)
    return tuple(out[:3])


def _curl(url, destinazione=None, tempo=30):
    cmd = ["/usr/bin/curl", "-sSfL", "--max-time", str(tempo), "-A", "MonitorStampanti",
           "-H", "Accept: application/vnd.github+json", url]
    if destinazione:
        cmd[1:1] = ["-o", destinazione]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out, _ = p.communicate()
        if p.returncode != 0:
            return None
        return True if destinazione else out
    except Exception:
        return None


class Aggiornatore(object):
    def __init__(self, versione, percorso_app, cartella_dati, prima_di_uscire, occupato):
        self.versione = versione
        self.app = percorso_app            # .../Monitor Stampanti.app (None se non e' un pacchetto)
        self.dati = cartella_dati
        self.prima_di_uscire = prima_di_uscire
        self.occupato = occupato           # funzione: True se c'e' una stampa in corso
        self.lock = threading.Lock()
        self.s = {"attuale": versione, "nuova": "", "note": "", "data": "", "controllato": 0,
                  "esito": "", "fase": ""}

    def stato(self):
        d = dict(self.s)
        d["disponibile"] = bool(self.s["nuova"]) and numeri(self.s["nuova"]) > numeri(self.versione)
        d["installabile"] = bool(self.app)
        return d

    # ------------------------------------------------ controllo
    def controlla(self):
        r = _curl("https://api.github.com/repos/%s/releases/latest" % REPO, tempo=15)
        self.s["controllato"] = time.time()
        if not r:
            self.s["esito"] = "offline"
            return False
        try:
            d = json.loads(r.decode("utf-8"))
            tag = d.get("tag_name") or ""
        except Exception:
            self.s["esito"] = "risposta_strana"
            return False
        self.s.update({"nuova": tag.lstrip("vV"), "tag": tag, "note": (d.get("body") or "")[:3000],
                       "data": (d.get("published_at") or "")[:10], "esito": "ok"})
        return numeri(tag) > numeri(self.versione)

    # ------------------------------------------------ installazione
    def installa(self):
        if not self.lock.acquire(False):
            return {"esito": "gia_in_corso"}
        try:
            return self._installa()
        finally:
            self.lock.release()

    def _fase(self, testo):
        self.s["fase"] = testo

    def _installa(self):
        if not self.app:
            return {"esito": "non_installabile"}
        tag = self.s.get("tag")
        if not tag:
            self.controlla()
            tag = self.s.get("tag")
        if not tag or numeri(tag) <= numeri(self.versione):
            return {"esito": "gia_aggiornato"}
        tmp = tempfile.mkdtemp(prefix="monitor-agg-")
        try:
            self._fase("scarico la versione " + tag.lstrip("v"))
            zp = os.path.join(tmp, "nuova.zip")
            if not _curl("https://github.com/%s/archive/refs/tags/%s.zip" % (REPO, tag), zp, tempo=300):
                return self._errore("download non riuscito")
            self._fase("controllo la firma")
            with zipfile.ZipFile(zp) as z:
                nomi = z.namelist()
                radice = nomi[0].split("/")[0] + "/"
                try:
                    manifesto = z.read(radice + "manifesto.json")
                    firma_txt = z.read(radice + "manifesto.firma").decode("ascii").strip()
                except KeyError:
                    return self._errore("manifesto mancante")
                m = firme.verifica_manifesto(manifesto, firma_txt)
                if not m:
                    return self._errore("firma non valida")
                if numeri(m.get("versione")) != numeri(tag):
                    return self._errore("versione del manifesto diversa")
                elenco = m.get("file") or {}
                cartella = os.path.join(tmp, "nuova")
                dest_app = os.path.join(cartella, NOME_APP)
                pref = radice + NOME_APP + "/"
                for nome in nomi:
                    if not nome.startswith(pref) or nome.endswith("/"):
                        continue
                    rel = nome[len(pref):]
                    if "__pycache__/" in rel or rel.endswith(".pyc") or rel.endswith(".DS_Store"):
                        continue
                    if rel not in elenco or ".." in rel.split("/"):
                        return self._errore("file non previsto: " + rel)
                    out = os.path.join(dest_app, *rel.split("/"))
                    if not os.path.isdir(os.path.dirname(out)):
                        os.makedirs(os.path.dirname(out))
                    with open(out, "wb") as f:
                        f.write(z.read(nome))
            for rel, impronta in elenco.items():
                p = os.path.join(dest_app, *rel.split("/"))
                if not os.path.isfile(p) or firme.hash_file(p) != impronta:
                    return self._errore("file alterato o mancante: " + rel)
            for rel in m.get("eseguibili") or []:
                os.chmod(os.path.join(dest_app, *rel.split("/")), 0o755)
            self._fase("installo e riavvio")
            self._sostituisci_e_riavvia(dest_app, tmp)
            return {"esito": "riavvio"}
        except Exception as e:
            return self._errore(str(e))

    def _errore(self, testo):
        self.s["fase"] = ""
        self.s["esito"] = "errore: " + testo
        return {"esito": "errore", "motivo": testo}

    def _sostituisci_e_riavvia(self, nuova, tmp):
        vecchia = os.path.join(self.dati, "versione-precedente.app")
        script = os.path.join(tmp, "sostituisci.sh")
        with open(script, "w") as f:
            f.write('''#!/bin/bash
# attende la chiusura del programma, tiene da parte la versione attuale e mette la nuova
while kill -0 %(pid)d 2>/dev/null; do sleep 0.5; done
rm -rf "%(vecchia)s"
mv "%(app)s" "%(vecchia)s" || exit 1
if ! mv "%(nuova)s" "%(app)s"; then mv "%(vecchia)s" "%(app)s"; open "%(app)s"; exit 1; fi
/usr/bin/xattr -dr com.apple.quarantine "%(app)s" 2>/dev/null
/usr/bin/touch "%(app)s"
sleep 1
open "%(app)s"
rm -rf "%(tmp)s"
''' % {"pid": os.getpid(), "vecchia": vecchia, "app": self.app, "nuova": nuova, "tmp": tmp})
        os.chmod(script, 0o755)
        subprocess.Popen(["/bin/bash", script], close_fds=True, preexec_fn=os.setsid,
                         stdout=open(os.devnull, "w"), stderr=subprocess.STDOUT)
        try:
            self.prima_di_uscire()
        except Exception:
            pass
        threading.Thread(target=lambda: (time.sleep(0.8), os._exit(0))).start()

    # ------------------------------------------------ ciclo in sottofondo
    def ciclo(self, automatico):
        time.sleep(60)
        while True:
            try:
                if time.time() - self.s["controllato"] > CONTROLLO_OGNI:
                    self.controlla()
                if automatico() and self.stato()["disponibile"] and self.app:
                    ora = time.localtime().tm_hour
                    if not self.occupato() and (ora < 6 or ora >= 21):
                        self.installa()
            except Exception:
                pass
            time.sleep(300)


def crea_manifesto(cartella_app, versione):
    """Usato da pubblica_versione.py: elenco firmabile dei file dell'app."""
    elenco, eseguibili = {}, []
    for base, _dirs, files in os.walk(cartella_app):
        _dirs[:] = [x for x in _dirs if x != "__pycache__"]
        for n in sorted(files):
            if n == ".DS_Store" or n.endswith(".pyc"):
                continue
            p = os.path.join(base, n)
            rel = os.path.relpath(p, cartella_app).replace(os.sep, "/")
            elenco[rel] = firme.hash_file(p)
            if os.access(p, os.X_OK):
                eseguibili.append(rel)
    m = {"app": "Monitor Stampanti", "versione": versione, "autore": "Francesco Bondi - Ricordi Appesi",
         "file": elenco, "eseguibili": sorted(eseguibili)}
    return json.dumps(m, indent=1, sort_keys=True).encode("utf-8")

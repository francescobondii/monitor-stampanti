# -*- coding: utf-8 -*-
# Monitor Stampanti
# Copyright (c) 2026 Francesco Bondi - Ricordi Appesi, Faenza (RA)
# https://ricordiappesi.com - https://francescobondi.net - Instagram @ricordiappesi_
# Software libero con licenza MIT (vedi LICENSE): chi lo riusa deve citare l'autore.
"""
Finestra vera di Monitor Stampanti (PyObjC, incluso nel Python di sistema di macOS).

- La finestra mostra la pagina del monitor in una WebView, senza browser.
- Chiudendo la finestra il programma resta attivo: icona nella barra dei menu
  in alto a destra, con il numero di stampe in corso.
- Dal menu dell'icona: apri, avvio automatico al login, apri nel browser, esci.
"""
from __future__ import print_function

import os
import sys

import subprocess
import re

import objc
import lingue
T = lingue.t
from Foundation import NSObject, NSURL, NSURLRequest, NSMakeRect, NSTimer
from AppKit import (NSApplication, NSWindow, NSStatusBar, NSMenu, NSMenuItem,
                    NSImage, NSWorkspace, NSScreen, NSColor, NSCursor, NSSound, NSView)
try:
    from AppKit import NSAnimationContext
except ImportError:
    NSAnimationContext = None
from WebKit import WebView

try:
    from Quartz import CGEventSourceSecondsSinceLastEventType
except Exception:
    CGEventSourceSecondsSinceLastEventType = None

LIVELLO_SALVASCHERMO = 1000              # sopra la barra dei menu e il Dock
OGNI_SPAZIO = 1 | 256                    # visibile in tutte le scrivanie e sopra le app a tutto schermo


def secondi_inattivita():
    """Secondi dall'ultimo movimento del mouse o tasto premuto, su tutto il Mac."""
    if CGEventSourceSecondsSinceLastEventType is not None:
        try:
            return float(CGEventSourceSecondsSinceLastEventType(0, 0xFFFFFFFF))
        except Exception:
            pass
    try:
        out = subprocess.Popen(["ioreg", "-c", "IOHIDSystem", "-d", "4"], stdout=subprocess.PIPE).communicate()[0]
        m = re.search(r'"HIDIdleTime" = (\d+)', out.decode("utf-8", "replace"))
        if m:
            return int(m.group(1)) / 1e9
    except Exception:
        pass
    return 0.0


TUTTO_SCHERMO = 128                      # la finestra principale puo' andare a tutto schermo
NORMALE = 0                              # icona nel Dock (solo mentre e' a tutto schermo)
ENTRATA_OROLOGIO = 1.3                   # secondi della dissolvenza in entrata
USCITA_OROLOGIO = 1.1


def esegui_nella_pagina(vista, codice):
    try:
        vista.stringByEvaluatingJavaScriptFromString_(codice)
    except Exception:
        pass


NOME_APP = u"Monitor Stampanti"


def nome_e_icona_prima_di_partire():
    """Il programma gira dentro il Python di sistema: senza questo macOS lo chiama "Python"
    nella barra dei menu e nel Dock. Va fatto prima di creare l'applicazione."""
    try:
        from Foundation import NSBundle, NSProcessInfo
        b = NSBundle.mainBundle()
        for info in (b.localizedInfoDictionary(), b.infoDictionary()):
            if info is not None:
                info[u"CFBundleName"] = NOME_APP
                info[u"CFBundleDisplayName"] = NOME_APP
        NSProcessInfo.processInfo().setProcessName_(NOME_APP)
    except Exception as e:
        sys.stderr.write("nome dell'app: %s\n" % e)


_icona = []


def metti_icona(cartella):
    """Icona di Monitor Stampanti al posto di quella di Python (Dock e cmd-tab)."""
    try:
        if not _icona:
            for p in (os.path.join(cartella, "icona.icns"), os.path.join(cartella, "..", "Resources", "icona.icns")):
                if os.path.exists(p):
                    img = NSImage.alloc().initWithContentsOfFile_(p)
                    if img is not None:
                        _icona.append(img)
                        break
        if _icona:
            NSApplication.sharedApplication().setApplicationIconImage_(_icona[0])
    except Exception:
        pass


def pagina_visibile(c, visibile):
    """Finestra nascosta o coperta dall'orologio: la pagina rallenta e ferma le animazioni."""
    esegui_nella_pagina(c.vista, "window.visibile && visibile(%s)" % ("true" if visibile else "false"))


def dissolvi(finestra, alfa, durata):
    """Porta la trasparenza della finestra ad alfa con un'animazione morbida."""
    if NSAnimationContext is None:
        finestra.setAlphaValue_(alfa)
        return
    try:
        NSAnimationContext.beginGrouping()
        NSAnimationContext.currentContext().setDuration_(durata)
        finestra.animator().setAlphaValue_(alfa)
        NSAnimationContext.endGrouping()
    except Exception:
        finestra.setAlphaValue_(alfa)

STILE_FINESTRA = 1 | 2 | 4 | 8          # titolo, chiudi, riduci, ridimensiona
BUFFERED = 2
ACCESSORIA = 1                           # niente icona nel Dock, solo barra dei menu
AUTORESIZE = 2 | 16                      # larghezza e altezza seguono la finestra
LUNGHEZZA_VARIABILE = -1.0
ETICHETTA_AGENTE = "com.ricordiappesi.monitorstampanti"


def _plist_avvio():
    return os.path.expanduser("~/Library/LaunchAgents/%s.plist" % ETICHETTA_AGENTE)


def avvio_automatico_attivo():
    return os.path.exists(_plist_avvio())


def imposta_avvio_automatico(attivo, percorso_app):
    p = _plist_avvio()
    if not attivo:
        try:
            os.remove(p)
        except OSError:
            pass
        return
    if not percorso_app:
        return
    cartella = os.path.dirname(p)
    if not os.path.isdir(cartella):
        os.makedirs(cartella)
    def esc(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    testo = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>\n'
        '  <key>Label</key><string>%s</string>\n'
        '  <key>ProgramArguments</key><array>\n'
        '    <string>/usr/bin/open</string><string>-a</string><string>%s</string>\n'
        '    <string>--args</string><string>--nascosto</string>\n'
        '  </array>\n'
        '  <key>RunAtLoad</key><true/>\n'
        '</dict></plist>\n') % (ETICHETTA_AGENTE, esc(percorso_app))
    if isinstance(testo, bytes) is False and sys.version_info[0] == 2:
        testo = testo.encode("utf-8")
    with open(p, "w") as f:
        f.write(testo)


def aggiungi(bersaglio, menu, titolo, azione, tasto):
    v = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(titolo, azione, tasto)
    if azione:
        v.setTarget_(bersaglio)
    menu.addItem_(v)
    return v


SENZA_BORDI = 0
CHIOSCO = (1 << 1) | (1 << 3)            # Dock e barra dei menu nascosti mentre l'app e' davanti


class FinestraChiosco(NSWindow):
    """Una finestra senza bordi normalmente non riceve la tastiera: questa si'."""

    def canBecomeKeyWindow(self):
        return True

    def canBecomeMainWindow(self):
        return True


# Nota: nella classe qui sotto ogni metodo e' un selettore Objective-C, quindi
# i trattini bassi nei nomi corrispondono ai due punti (uno per argomento).
class Controllore(NSObject):

    def applicationDidFinishLaunching_(self, notifica):
        metti_icona(self.cartella)
        self.creaMenuPrincipale()
        self.creaIconaMenu()
        self.creaFinestra()
        # parte sempre a tutto schermo, come un chiosco
        self.mostra_(None)
        self.performSelector_withObject_afterDelay_("entraChiosco:", None, 0.6)
        self.timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            3.0, self, "aggiornaIcona:", None, True)

    def applicationShouldHandleReopen_hasVisibleWindows_(self, app, visibili):
        self.mostra_(None)
        return True

    def applicationShouldTerminateAfterLastWindowClosed_(self, app):
        return False

    # --- finestra

    def creaFinestra(self):
        rett = NSMakeRect(80, 80, 1360, 860)
        w = FinestraChiosco.alloc().initWithContentRect_styleMask_backing_defer_(
            rett, STILE_FINESTRA, BUFFERED, False)
        w.setTitle_(u"Monitor Stampanti")
        w.setReleasedWhenClosed_(False)
        w.setMinSize_((980, 600))
        w.setDelegate_(self)
        w.setFrameAutosaveName_(u"MonitorStampantiFinestra")
        if not w.setFrameUsingName_(u"MonitorStampantiFinestra"):
            w.center()
        vista = WebView.alloc().initWithFrame_frameName_groupName_(
            w.contentView().bounds(), None, None)
        vista.setAutoresizingMask_(AUTORESIZE)
        vista.setUIDelegate_(self)
        vista.setPolicyDelegate_(self)
        try:
            # Tab passa da un elemento all'altro della pagina, non solo fra i campi dei moduli
            vista.preferences().setTabsToLinks_(True)
        except Exception:
            pass
        w.setContentView_(vista)
        vista.mainFrame().loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(self.url)))
        self.finestra = w
        self.vista = vista

    def windowShouldClose_(self, finestra):
        # chiudere la finestra la nasconde soltanto: il monitor continua a lavorare
        if self.chiosco:
            # in modalita' chiosco cmd-W non nasconde niente: si esce dal chiosco con il pulsante o ctrl-cmd-F
            return False
        finestra.orderOut_(None)
        pagina_visibile(self, False)
        return False

    def mostra_(self, mittente):
        NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
        self.finestra.makeKeyAndOrderFront_(None)
        if self.chiosco:
            self.applicaChiosco_(None)
        pagina_visibile(self, True)

    def windowDidMiniaturize_(self, notifica):
        pagina_visibile(self, False)

    def windowDidDeminiaturize_(self, notifica):
        pagina_visibile(self, True)

    def mostraDaAltroThread(self):
        self.performSelectorOnMainThread_withObject_waitUntilDone_("mostra:", None, False)

    # --- modalita' chiosco: la finestra copre tutto lo schermo, senza bordi, Dock e barra dei menu nascosti.
    #     Si entra all'avvio; si esce con il pulsante in alto, con ctrl-cmd-F o uscendo con cmd-Q.

    def schermoPrincipale(self):
        schermi = NSScreen.screens()
        return schermi[0] if schermi and len(schermi) else NSScreen.mainScreen()

    def entraChiosco_(self, x):
        app = NSApplication.sharedApplication()
        w = self.finestra
        if not self.chiosco:
            self.cornice = w.frame()
        self.chiosco = True
        app.setActivationPolicy_(NORMALE)
        metti_icona(self.cartella)
        w.setStyleMask_(SENZA_BORDI)
        w.setFrame_display_(self.schermoPrincipale().frame(), True)
        app.activateIgnoringOtherApps_(True)
        w.makeKeyAndOrderFront_(None)
        self.applicaChiosco_(None)
        pagina_visibile(self, True)
        # il Dock a volte rimette l'icona di Python subito dopo il cambio: la si rimette ancora
        self.performSelector_withObject_afterDelay_("rimettiIcona:", None, 0.4)
        self.performSelector_withObject_afterDelay_("applicaChiosco:", None, 0.6)
        self.performSelector_withObject_afterDelay_("rimettiIcona:", None, 1.5)

    def applicaChiosco_(self, x):
        if not self.chiosco:
            return
        try:
            NSApplication.sharedApplication().setPresentationOptions_(CHIOSCO)
        except Exception as e:
            sys.stderr.write("chiosco: %s\n" % e)
        self.finestra.setFrame_display_(self.schermoPrincipale().frame(), True)

    def esciChiosco_(self, x):
        app = NSApplication.sharedApplication()
        self.chiosco = False
        try:
            app.setPresentationOptions_(0)
        except Exception:
            pass
        w = self.finestra
        w.setStyleMask_(STILE_FINESTRA)
        if self.cornice is not None:
            w.setFrame_display_(self.cornice, True)
        w.setTitle_(NOME_APP)
        app.setActivationPolicy_(ACCESSORIA)
        self.mostra_(None)

    def tuttoSchermo_(self, mittente):
        if self.chiosco:
            self.esciChiosco_(None)
        else:
            self.entraChiosco_(None)

    def tuttoSchermoDaAltroThread(self):
        self.performSelectorOnMainThread_withObject_waitUntilDone_("tuttoSchermo:", None, False)

    def rimettiIcona_(self, x):
        metti_icona(self.cartella)

    def applicationDidBecomeActive_(self, notifica):
        if self.chiosco:
            metti_icona(self.cartella)
            self.applicaChiosco_(None)

    def applicationDidChangeScreenParameters_(self, notifica):
        # monitor cambiato o risoluzione diversa: la finestra torna a coprire tutto lo schermo
        if self.chiosco:
            self.applicaChiosco_(None)

    # --- risveglio: lo schermo lo riaccende il motore (rete.riaccendi_schermo); qui si porta davanti la finestra

    def svegliaDaAltroThread(self):
        if self.chiosco:
            self.performSelectorOnMainThread_withObject_waitUntilDone_("mostra:", None, False)

    def suonoDaAltroThread(self):
        self.performSelectorOnMainThread_withObject_waitUntilDone_("suona:", None, False)

    def suona_(self, mittente):
        try:
            suono = NSSound.soundNamed_(u"Basso") or NSSound.soundNamed_(u"Sosumi")
            if suono is not None:
                suono.play()
        except Exception:
            pass

    # --- link esterni e finestre di dialogo della pagina

    def webView_decidePolicyForNewWindowAction_request_newFrameName_decisionListener_(
            self, vista, azione, richiesta, nome, ascoltatore):
        NSWorkspace.sharedWorkspace().openURL_(richiesta.URL())
        ascoltatore.ignore()

    def webView_runJavaScriptAlertPanelWithMessage_initiatedByFrame_(self, vista, messaggio, frame):
        from AppKit import NSAlert
        a = NSAlert.alloc().init()
        a.setMessageText_(messaggio)
        a.runModal()

    def webView_runJavaScriptConfirmPanelWithMessage_initiatedByFrame_(self, vista, messaggio, frame):
        from AppKit import NSAlert
        a = NSAlert.alloc().init()
        a.setMessageText_(messaggio)
        a.addButtonWithTitle_(u"OK")
        a.addButtonWithTitle_(T(u"Annulla"))
        return a.runModal() == 1000

    # --- icona nella barra dei menu

    def creaIconaMenu(self):
        voce = NSStatusBar.systemStatusBar().statusItemWithLength_(LUNGHEZZA_VARIABILE)
        img = NSImage.alloc().initWithContentsOfFile_(os.path.join(self.cartella, "barra.png"))
        if img is not None:
            img.setSize_((18, 18))
            img.setTemplate_(True)
            voce.setImage_(img)
        else:
            voce.setTitle_(T(u"Stampanti"))
        voce.setHighlightMode_(True)
        voce.setToolTip_(u"Monitor Stampanti")

        menu = NSMenu.alloc().init()
        menu.setAutoenablesItems_(False)
        self.voceStato = aggiungi(self, menu, T(u"Nessuna stampa in corso"), None, u"")
        self.voceStato.setEnabled_(False)
        menu.addItem_(NSMenuItem.separatorItem())
        aggiungi(self, menu, T(u"Apri Monitor Stampanti"), "mostra:", u"")
        aggiungi(self, menu, T(u"Apri nel browser"), "apriBrowser:", u"")
        menu.addItem_(NSMenuItem.separatorItem())
        self.voceAvvio = aggiungi(self, menu, T(u"Apri all'accensione del Mac"), "cambiaAvvio:", u"")
        self.voceAvvio.setState_(1 if avvio_automatico_attivo() else 0)
        menu.addItem_(NSMenuItem.separatorItem())
        aggiungi(self, menu, T(u"Esci da Monitor Stampanti"), "esci:", u"q")
        voce.setMenu_(menu)
        self.voceBarra = voce

    def aggiornaIcona_(self, timer):
        try:
            n, problema = self.conta()
        except Exception:
            return
        titolo = u""
        if n:
            titolo = u" %d" % n
        if problema:
            titolo += u" !"
        self.voceBarra.setTitle_(titolo)
        if n == 0:
            testo = T(u"Nessuna stampa in corso")
        elif n == 1:
            testo = T(u"1 stampa in corso")
        else:
            testo = T(u"%d stampe in corso") % n
        if problema:
            testo += u" · " + T(u"una stampante ha un problema")
        self.voceStato.setTitle_(testo)

    def apriBrowser_(self, mittente):
        NSWorkspace.sharedWorkspace().openURL_(NSURL.URLWithString_(self.url))

    def cambiaAvvio_(self, mittente):
        nuovo = not avvio_automatico_attivo()
        try:
            imposta_avvio_automatico(nuovo, self.app)
        except Exception as e:
            sys.stderr.write("avvio automatico: %s\n" % e)
        self.voceAvvio.setState_(1 if avvio_automatico_attivo() else 0)

    def esci_(self, mittente):
        try:
            NSApplication.sharedApplication().setPresentationOptions_(0)
        except Exception:
            pass
        try:
            self.modalita["prima_di_uscire"]()
        except Exception:
            pass
        os._exit(0)

    # --- menu dell'applicazione (scorciatoie da tastiera)

    def creaMenuPrincipale(self):
        principale = NSMenu.alloc().init()
        app_voce = NSMenuItem.alloc().init()
        principale.addItem_(app_voce)
        app_menu = NSMenu.alloc().initWithTitle_(u"Monitor Stampanti")
        aggiungi(self, app_menu, T(u"Esci da Monitor Stampanti"), "esci:", u"q")
        app_voce.setSubmenu_(app_menu)

        mod_voce = NSMenuItem.alloc().init()
        principale.addItem_(mod_voce)
        mod_menu = NSMenu.alloc().initWithTitle_(T(u"Composizione"))
        for titolo, azione, tasto in ((T(u"Copia"), "copy:", u"c"), (T(u"Seleziona tutto"), "selectAll:", u"a")):
            mod_menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(titolo, azione, tasto))
        mod_voce.setSubmenu_(mod_menu)

        fin_voce = NSMenuItem.alloc().init()
        principale.addItem_(fin_voce)
        fin_menu = NSMenu.alloc().initWithTitle_(T(u"Finestra"))
        fin_menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            T(u"Chiudi finestra"), "performClose:", u"w"))
        fin_menu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
            T(u"Riduci"), "performMiniaturize:", u"m"))
        voce = aggiungi(self, fin_menu, T(u"Tutto schermo (chiosco)"), "tuttoSchermo:", u"f")
        voce.setKeyEquivalentModifierMask_((1 << 18) | (1 << 20))   # ctrl + cmd
        fin_voce.setSubmenu_(fin_menu)
        NSApplication.sharedApplication().setMainMenu_(principale)


def avvia(url, conta, modalita, percorso_app, nascosto=False, imp=None, stampa=None):
    nome_e_icona_prima_di_partire()
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(ACCESSORIA)
    c = Controllore.alloc().init()
    c.url = url
    c.conta = conta
    c.app = percorso_app
    c.nascosto = nascosto
    c.cartella = os.path.dirname(os.path.abspath(__file__))
    c.imp = imp if imp is not None else {"salva": False}
    c.stampa = stampa or (lambda: False)
    modalita["mostra"] = c.mostraDaAltroThread
    modalita["salvaschermo"] = None
    modalita["sveglia"] = c.svegliaDaAltroThread
    modalita["suono"] = c.suonoDaAltroThread
    modalita["tutto_schermo"] = c.tuttoSchermoDaAltroThread
    c.chiosco = False
    c.cornice = None
    c.modalita = modalita
    app.setDelegate_(c)
    _tieni_vivi.append(c)
    try:
        from PyObjCTools import AppHelper
        AppHelper.runEventLoop()
    except ImportError:
        app.run()
    os._exit(0)


_tieni_vivi = []

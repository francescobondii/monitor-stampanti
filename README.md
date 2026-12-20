<p align="center"><img src="logo/logo-titolo.svg" alt="Monitor Stampanti di Francesco Bondi, Ricordi Appesi" width="560"></p>

Monitor Stampanti è un'app per Mac che tiene d'occhio tutte le stampanti collegate a un Mac che fa da server di stampa per gli altri computer. Mostra su un solo schermo inchiostri, toner, vassoi della carta, stampe in corso e in coda, chi le ha mandate e lo stato della rete.

L'ho scritta per lo studio [Ricordi Appesi](https://ricordiappesi.com) a Faenza, dove un vecchio Mac resta acceso tutto il giorno e passa le stampe alle stampanti dello studio.

## Cosa fa

- Livelli di inchiostro e toner, unità di recupero e ogni vassoio della carta, con il vassoio vuoto segnato in rosso senza dare errore a tutta la stampante
- Stampe in corso e in coda, anche quelle mandate da altri computer o direttamente in Wi-Fi alla stampante
- Registro delle stampe degli ultimi 180 giorni, esportabile in CSV
- Pannello Rete con i computer che stampano, router, internet e storico dei tempi di risposta
- Scheda di ogni stampante con contatori, display, sportelli, avvisi e tutte le caratteristiche dichiarate
- Accesso dalla rete in sola lettura per i computer che autorizzi con il loro indirizzo IP
- Avvio a tutto schermo, orologio, uso completo da tastiera, caratteri a scelta
- Aggiornamenti automatici firmati: il Mac installa solo versioni pubblicate qui e firmate dall'autore

Gira con il Python già presente in macOS 10.13, 10.14 e 10.15 e non installa niente. Parla con CUPS e con le stampanti via IPP e SNMP.

## Installazione

1. Scarica l'ultima versione dalla pagina [Releases](https://github.com/francescobondii/monitor-stampanti/releases) (il file zip del codice contiene l'app).
2. Trascina `Monitor Stampanti.app` in Applicazioni.
3. La prima volta fai clic con il tasto destro sull'app, scegli Apri e conferma.

Da lì in poi l'app si aggiorna da sola. Le istruzioni complete sono in [Leggimi.txt](Leggimi.txt).

## Come funzionano gli aggiornamenti

Ogni versione contiene `manifesto.json`, con l'impronta SHA-256 di ogni file dell'app, e `manifesto.firma`, la firma Ed25519 dell'autore. L'app scarica la versione, controlla firma e impronte e solo dopo sostituisce sé stessa. Se un file non corrisponde, l'aggiornamento non parte. La versione precedente resta in `~/Library/Application Support/Monitor Stampanti/versione-precedente.app`.

## Sostieni il progetto

Monitor Stampanti è gratuito e tutte le funzioni sono libere. Se ti è utile puoi sostenerlo su [GitHub Sponsors](https://github.com/sponsors/francescobondii).

## Licenza

Copyright © 2026 Francesco Bondi · Ricordi Appesi, Faenza (RA).

Distribuito con [licenza MIT](LICENSE): puoi usarlo, modificarlo e ridistribuirlo, anche per lavoro, a patto di mantenere la nota di copyright e la licenza. Le versioni modificate devono usare un nome e un logo diversi. I caratteri Figtree e Fira Code sono inclusi con licenza SIL Open Font License 1.1.

## Autore

Francesco Bondi, fotografo a Faenza dal 2009 e fondatore di Ricordi Appesi.

[ricordiappesi.com](https://ricordiappesi.com) · [francescobondi.net](https://francescobondi.net) · [Instagram @ricordiappesi_](https://www.instagram.com/ricordiappesi_/)

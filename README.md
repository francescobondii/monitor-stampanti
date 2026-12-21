<p align="center"><img src="logo/logo-titolo.svg" alt="Monitor Stampanti by Francesco Bondi, Ricordi Appesi" width="560"></p>

Monitor Stampanti is a Mac app that keeps an eye on every printer connected to a Mac acting as print server for the other computers. On one screen it shows ink, toner, paper trays, jobs printing and queued, who sent them and the state of the network.

I wrote it for the [Ricordi Appesi](https://ricordiappesi.com) studio in Faenza, Italy, where an old Mac stays on all day and passes jobs to the studio printers.

The app is available in English, Italian and Spanish. It follows the macOS language and can be switched in Settings.

## What it does

- Ink and toner levels, maintenance boxes and every paper tray, with an empty tray marked in red without putting the whole printer in error
- Jobs printing and queued, including those sent from other computers or straight to the printer over Wi-Fi
- A log of the last 180 days of jobs, exportable to CSV
- A Network panel with the computers that print, router, internet and response time history
- A details page for each printer with counters, display, doors, alerts and every property it reports
- Read-only network access for the computers you authorise by IP address
- Full-screen start, clock, full keyboard control, choice of fonts
- Signed automatic updates: the Mac only installs versions published here and signed by the author

It runs on the Python that ships with macOS 10.13, 10.14 and 10.15 and installs nothing. It talks to CUPS and to the printers over IPP and SNMP.

## Install

1. Download the latest version from the [Releases](https://github.com/francescobondii/monitor-stampanti/releases) page (the source zip contains the app).
2. Drag `Monitor Stampanti.app` to Applications.
3. The first time, right-click the app, choose Open and confirm.

From then on the app updates itself. Full instructions are in [ReadMe.txt](ReadMe.txt) (English), [Leggimi.txt](Leggimi.txt) (Italian, with the version history) and [Leeme.txt](Leeme.txt) (Spanish).

## How updates work

Each version contains `manifesto.json`, with the SHA-256 fingerprint of every file in the app, and `manifesto.firma`, the author's Ed25519 signature. The app downloads the version, checks the signature and the fingerprints, and only then replaces itself. If a file does not match, the update does not start. The previous version stays in `~/Library/Application Support/Monitor Stampanti/versione-precedente.app`.

## Languages

The interface text is written in Italian in the code. `lingue.json`, inside the app, maps every Italian string to its English and Spanish version; entries with `%s` or `%d` are patterns where the values stay as they are. To fix a translation, edit that file.

## Support the project

Monitor Stampanti is free and every feature is open. If it is useful to you, you can support it on [GitHub Sponsors](https://github.com/sponsors/francescobondii).

## License

Copyright © 2026 Francesco Bondi · Ricordi Appesi, Faenza (RA), Italy.

Released under the [MIT license](LICENSE): you can use, change and redistribute it, also for work, as long as you keep the copyright notice and the license. Modified versions must use a different name and logo. The Figtree and Fira Code fonts are included under the SIL Open Font License 1.1.

## Author

Francesco Bondi, photographer in Faenza since 2009 and founder of Ricordi Appesi.

[ricordiappesi.com](https://ricordiappesi.com) · [francescobondi.net](https://francescobondi.net) · [Instagram @ricordiappesi_](https://www.instagram.com/ricordiappesi_/)

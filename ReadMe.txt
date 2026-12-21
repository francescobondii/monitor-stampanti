MONITOR STAMPANTI 4.8.0 - for macOS 10.13, 10.14 and 10.15
© 2026 Francesco Bondi · Ricordi Appesi, Faenza (RA), Italy
https://ricordiappesi.com · https://francescobondi.net · Instagram @ricordiappesi_
Code and releases: https://github.com/francescobondii/monitor-stampanti
Free software under the MIT licence (LICENSE file): you can use, change and
share it, also for work, as long as the author is credited.
(Italiano: Leggimi.txt · Español: Leeme.txt)

Monitor Stampanti ("printer monitor") shows every printer added to this Mac
on one screen: ink, toner, paper trays, jobs in progress (including jobs
sent from other computers) and the network. It is meant for a Mac that acts
as the print server for the other computers in an office or studio.

Language
The program speaks Italian, English and Spanish. By default it follows the
macOS language (System Preferences > Language & Region); if that is none of
the three it uses English. You can change it in Settings > Language. The
page reloads straight away; the menu bar icon menu changes at the next
launch. The CSV export of the print log uses the chosen language too.

Installation
1. Quit the previous version if it is open (menu bar icon, "Quit Monitor
   Stampanti"). If it stays open, the new one closes it by itself.
2. Double-click the zip and drag "Monitor Stampanti" to Applications,
   replacing the old one.
3. The first time, right-click (or ctrl-click) the app, choose Open and
   confirm. This is needed because the app is not signed by Apple.

The screen
- At the top, the status bar: last update, reachable printers, jobs
  printing and queued, jobs and pages today, errors and network. Click
  "Network" to open network monitoring.
- One card per printer, with status, current job, cartridges, other
  supplies, trays and a technical line (protocol, address, response time
  with one bar per minute for the last 20 minutes, total pages, last
  update). Cards are sorted by name and do not move; the card of a printer
  that is working has a blinking green border. If a printer has an error a
  red triangle blinks.
- On the right, the "Printing" column, refreshed every few seconds.
- At the bottom, the event bar: click it to see the whole history.
- Everything fits the screen without scrolling.

The print queue
Click the job in progress (in the card or in the "Printing" column): the
macOS queue window of that printer opens and, in the program, the printer
details open on the Queue tab with all waiting and printing jobs.

Printer details
Click a card: the details show levels, supplies, printer data, figures for
the last days, a pages chart and the tabs Queue, Jobs, Events, Inside the
printer, Network (response time, lost responses, last 24 hours, addresses
and network events) and Specifications. Close with the X, with "All
printers" or with the Esc key.

The network
The Network panel opens from "Network" at the top and scrolls down:
- Summary: this Mac, internet, router, computers and printers responding.
- This Mac: Wi-Fi and signal, address, router, internet, names (DNS),
  sharing, and the list of connected printers (USB, network, Bonjour).
- Computers: for each one, the printers it uses through this Mac and how
  many jobs it sent to each in the last 30 days.
- Network printers: how long each one takes to respond.
- Network events.
Each bar is one minute: green responds, brown is slow, red does not
respond, grey not measured yet.

When a job starts (Settings)
- Wake the display: macOS treats it like a mouse movement, so the monitor
  comes back on even if it was off.
- Close the macOS screen saver. If the Mac asks for a password the login
  screen appears: unlocking is up to you.
- Keep the Mac awake: the display may turn off, the Mac stays on and
  receives jobs.
- Test now: turns the display off and back on after 10 seconds, so you see
  straight away whether it works on your Mac.

Fonts (Settings, Appearance)
Choose the text font (Figtree, System, Helvetica Neue, Avenir Next, Gill
Sans, Verdana, Georgia) and the number font (Fira Code, Menlo, Courier New
or the same as the text). A preview is shown underneath.

Updates (Settings, Updates)
Every 6 hours the program checks GitHub for a new version. You can check
straight away and install with one click. With "Install automatically" on,
the new version installs at night (9 pm to 6 am) when nobody is printing.
Every version is signed by Francesco Bondi: if a single file does not match
the signature, the update does not start. The previous version stays in
Application Support/Monitor Stampanti as versione-precedente.app.

Network access (Settings, Network access)
Turn on "Open the monitor to authorised computers" and add the IP address
of each computer (with a name, if you like). On those computers the monitor
opens in the browser at the address shown there (port 47632), read-only: no
settings and no buttons that act on the Mac. Other addresses see a "This
computer is not authorised" page. Give each computer a fixed IP in the
router. The first time macOS may ask whether to accept incoming
connections: answer Allow.

Jobs from other Macs
macOS usually hides the document, user and computer of jobs coming from
other Macs. In Print log there is the "Show names and computers" button: it
asks for an administrator password, saves a copy of the print configuration
(cupsd.conf) and changes it. "Hide them again" puts it back as it was.

Keyboard
Tab moves between controls, Return or Space opens the selected one, the
arrows move between printers, 1 to 9 open the printer in that position,
R network, S print log, E events, I settings, P macOS Printers & Scanners,
Esc closes the open panel, ctrl-cmd-F leaves or returns to full screen.

Where the data is
In Library/Application Support/Monitor Stampanti in your home folder:
storico.json (jobs of the last 180 days), eventi.json (events of the last
90 days), impostazioni.json (settings), accessi.json (computers authorised over
the network). The log only fills while the
program is running: turn on "Open at login" from the menu bar icon.

Notes
- It uses the Python that ships with macOS 10.13-10.15, nothing to
  install. If the window cannot open, the monitor opens in the browser at
  http://127.0.0.1:47631.
- Internal data (display, counters, doors, alerts, serial number) depends
  on what each printer reports. Where it is missing it says "not reported".
- The Figtree and Fira Code fonts (SIL Open Font License) are included with
  their licences in the app's font folder: nothing is loaded from the
  internet.
- Network monitoring only uses commands already in macOS (ping, airport,
  route, dns-sd). No data leaves your network, apart from two small
  connection checks to 1.1.1.1 and 8.8.8.8 to know whether internet works,
  and the update check on GitHub (api.github.com and github.com) every 6
  hours.
- If something goes wrong, the error log is in
  Library/Logs/Monitor Stampanti.log in your home folder.

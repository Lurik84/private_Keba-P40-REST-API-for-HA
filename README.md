# Keba-P40-REST-API-for-HA

> **Experimenteller Test-Fork für Home Assistant.** Die Änderungen sind ausschließlich für Tests in einer Testumgebung gedacht und für Produktivsysteme ungeeignet. Neue GitHub-Releases werden als **Pre-Release** veröffentlicht.

Vielen Dank an **CCAndyG** für die ursprüngliche KEBA-P40-Integration. Dieser Fork baut auf seiner Arbeit auf. [Originalprojekt von CCAndyG](https://github.com/CCAndyG/Keba-P40-REST-API-for-HA)

## Version 0.5.1 – Fahrzeugstatus, Energiefluss und Hausspeicher

[Pre-Release v0.5.1](https://github.com/Lurik84/private_Keba-P40-REST-API-for-HA/releases/tag/v0.5.1) · [Test-Branch v5-test](https://github.com/Lurik84/private_Keba-P40-REST-API-for-HA/tree/v5-test) · [Änderungen seit 0.5.0](https://github.com/Lurik84/private_Keba-P40-REST-API-for-HA/compare/v0.5.0...v0.5.1)

Im automatisch angelegten Dashboard unter **Laden** zeigen Fahrzeug und Ladekabel, ob ein Auto angeschlossen ist. Die Überschrift unterscheidet den Steckerstatus, die offene Ladesitzung und den tatsächlichen Stromfluss. Daneben steht die momentan gemessene Leistung der KEBA. Die Ladegrenze lässt sich weiterhin getrennt einstellen.

![Animierte Vorschau der Energieflusskarte mit simulierten Werten](dashboards/keba-p40-energiefluss-051.gif)

Im Beispiel produziert die PV-Anlage **8,1 kW**. Das Haus verbraucht **850 W**, der Hausspeicher nimmt **1,25 kW** auf. Damit fließen **6 kW** vom EMMA-Zweig zum Abzweig. Davon gehen **4,14 kW** ins Auto und **1,86 kW** über den Hauptzähler ins Netz.

- **Energiefluss** zeigt den Hauptzähler vor den beiden parallelen Abgängen. Der Hauszweig umfasst PV, Huawei EMMA und Hausspeicher. Die KEBA hat eine eigene Leitung. Bewegte Striche zeigen die Richtung. Der Hauszweig ergibt sich rechnerisch aus Netzbezug minus Wallboxleistung, wobei Einspeisung negativ zählt. Bei höchstens 50 W je Leitung ruht die Animation. Die Karte berücksichtigt die Einstellung „Bewegung reduzieren“ des Endgeräts. Wenn Home Assistant über `sun.sun` den Sonnenuntergang meldet, erscheint die Nachtszene.
- **Kompakt** zeigt Fahrzeugstatus, Leistung, PV-/Netzaufteilung und Bedienelemente. Die große Szene, Hauswerte und Sitzungsdetails entfallen in dieser Ansicht. Die separate Sitzungskurve bleibt unter der Karte erhalten.

[Alle Bedienelemente](dashboards/keba-p40-haus.png) · [Ladepause auf dem Smartphone](dashboards/keba-p40-pause-mobil.png) · [Leerer Parkplatz](dashboards/keba-p40-parkplatz.png) · [Kompaktansicht](dashboards/keba-p40-kurz.png)

### Installation und Speicher einrichten

1. Sichere die HA-Testinstanz. Wähle in HACS für diesen Fork die Vorabversion **v0.5.1** oder ersetze den vollständigen Ordner `custom_components/keba_p40` aus dem Release-Archiv. Starte HA neu und lade den Browser bzw. die Companion App vollständig neu. Die Grafik benötigt keine zusätzliche Karte und kein manuelles YAML.
2. Öffne **Einstellungen → Geräte & Dienste → KEBA P40 → Konfigurieren**. Scrolle unter die Auswahl für PV, Hauptzähler und Huawei EMMA. Die bisherigen Zuordnungen bleiben beim Update erhalten.
3. Wähle die vorhandenen Home-Assistant-Sensoren für den **Hausspeicher** aus und speichere. Alle drei Felder sind optional. Bereits ein einzelner Sensor blendet den Speicher ein.

| Feld | Passender HA-Messwert |
| --- | --- |
| Hausspeicher – Ladestand | 0 bis 100 % des stationären Speichers |
| Hausspeicher – Ladeleistung | Leistung in den Speicher in W oder kW |
| Hausspeicher – Entladeleistung | Leistung aus dem Speicher in W oder kW |

Verwende für die beiden Richtungen **getrennte Leistungssensoren**. Die Karte zeigt die Beträge an, auch bei negativ gemeldeter Entladeleistung. Ein einzelner vorzeichenbehafteter Leistungswert muss vorab in HA auf zwei Richtungen aufgeteilt werden. Fehlende oder ungültige Messwerte erscheinen als „–“. Ohne konfigurierte Speicherwerte entfällt die Speicheranzeige.

Die drei Speicherwerte dienen ausschließlich der Anzeige. Die PV-/Netzbilanz, die DKV-Berechnung und die Ladevorgaben bleiben unverändert. **Es gibt keine automatische Freigabe bei 90 % Speicherstand.** Die Grafik nutzt die vorhandenen HA-Zustände und löst keine weiteren REST-Abfragen an der KEBA aus.

### Was zeigt die Karte beim Laden?

| Anzeige | Bedeutung |
| --- | --- |
| Kein Fahrzeug verbunden | Die KEBA meldet einen getrennten Stecker. Der Parkplatz ist leer. |
| Noch nicht gestartet | Nach erkanntem Einstecken wurde bisher keine offene Sitzung beobachtet. |
| Sitzung gestartet | Die Sitzung ist offen. Die KEBA meldet noch keine aktive Ladung. |
| Laden läuft | „Wallbox lädt“ ist aktiv. Dafür gilt eine gemessene Leistung ab 100 W, bei fehlendem Messwert der KEBA-Status `CHARGING`. |
| Laden pausiert | Die KEBA meldet `SUSPENDED`. Das Fahrzeug bleibt sichtbar. |
| Laden gestoppt | Eine beobachtete Sitzung wurde beendet. Das Auto ist weiterhin angeschlossen. Der Beendigungsgrund ist unbekannt. |
| Keine offene Sitzung | Das Auto war beim HA-Start bereits verbunden. Der vorherige Verlauf ist unbekannt. |

Während der Phasenumschaltung erscheint der aktuelle Schritt. Bei fehlender Verbindung zur KEBA meldet die Karte den Ausfall. In der großen Ansicht bleiben Sitzungsenergie, aktive Phasen und angebotener Strom sichtbar, sofern die Box Werte liefert.

Die Unterscheidung zwischen „gestoppt“ und „noch nicht gestartet“ gilt vom letzten beobachteten Abstecken bis zum nächsten. Sie funktioniert auch bei geschlossenem Dashboard. Ein Neustart der Integration setzt die Beobachtung zurück. Sehr kurze Wechsel zwischen zwei Statusabrufen können unbemerkt bleiben. Standardmäßig erkennt die Integration Änderungen im Leerlauf innerhalb von **120 Sekunden**, bei offener Sitzung innerhalb von **15 Sekunden**. Beide Intervalle sind konfigurierbar.

### DKV und RFID

**Der normale Button „Laden starten“ entfällt.** Die Integration entfernt seine alte Entität beim Update für die jeweilige Wallbox. Prüfe eigene Dashboards und Automationen, die diese Entität verwendet haben. Die Admin-Aktion `keba_p40.start_charging` verlangt jetzt einen nicht leeren Wert im Feld `rfid_tag`. Ein Aufruf ohne Code wird vor dem Senden abgewiesen.

Wähle im Dashboard eine **RFID-Karte** und drücke **RFID-Start (Test)**. Die Auswahl allein löst keinen Start aus. Alternativ lässt sich eine bekannte Standardkarte in den Optionen hinterlegen. Bei gemeldetem getrenntem Stecker oder bereits offener Sitzung ist der RFID-Start auf der Karte deaktiviert. Die Freigabe und Abrechnung hängen weiterhin von Wallbox, Firmware und DKV ab. **Pausieren**, **Fortsetzen** und **Laden stoppen** bleiben erhalten. Fortsetzen setzt eine passende offene Sitzung voraus.

### Test der Vorabversion

Die Abbildungen zeigen die ausgelieferte Karte mit simulierten Messwerten. Prüfe am Gerät zuerst das Einstecken und die Freigabe per Karte. Vergleiche beim Laden Leistung und Stromrichtung mit deinen HA-Sensoren. Pausiere, setze die Sitzung fort und beende sie. Prüfe den Übergang von „Laden gestoppt“ zum leeren Parkplatz nach dem Abstecken. Die Anleitung für die automatisierten Tests folgt unter [Tests für Version 0.5](#tests-für-version-05).

## Version 0.5.0 – PV-Ladung und DKV-Mehrertrag

[Pre-Release v0.5.0](https://github.com/Lurik84/private_Keba-P40-REST-API-for-HA/releases/tag/v0.5.0) · [Test-Branch v5-test](https://github.com/Lurik84/private_Keba-P40-REST-API-for-HA/tree/v5-test)

Wie viel der Ladung stammt aus eigenem PV-Überschuss? Welchen Mehrertrag bringt diese Energie gegenüber der normalen Einspeisung? Version 0.5.0 schätzt beides aus den vorhandenen Messwerten. Die Auswertung läuft in Home Assistant, auch bei geschlossenem Dashboard. Sie verwendet die regulären Statusabrufe und sendet keine zusätzlichen Befehle an die Wallbox. Die automatische Überschussregelung bleibt ein eigener Entwicklungsschritt.

![Energiebilanz im Browser mit simulierten Monatswerten](dashboards/keba-p40-bilanz.png)

### Einrichten

1. Sichere die HA-Testinstanz. Wähle in HACS bei diesem Fork **v0.5.1** aus. Blende bei Bedarf Vorabversionen ein. Alternativ ersetze den vollständigen Ordner `custom_components/keba_p40` durch den gleichnamigen Ordner aus dem Release-Archiv.
2. Starte Home Assistant neu. Lade anschließend das Dashboard im Browser neu. Der Fork und das Original verwenden beide `keba_p40` und können innerhalb einer HA-Instanz nur nacheinander installiert werden.
3. Öffne **Einstellungen → Geräte & Dienste → KEBA P40 → Konfigurieren**. Bereits zugeordnete Sensoren bleiben erhalten. Scrolle zu den Energiesensoren und Tarifen.
4. Wähle beim **Hauptzähler am Netzanschluss** die saldierte Momentanleistung in W oder kW. Liefert der Zähler bei Netzbezug einen negativen Wert, deaktiviere **Hauptzähler meldet Netzbezug positiv**. PV-Wirkleistung und EMMA-Hausleistung ergänzen die Grafik.
5. Trage die **DKV-Rückvergütung** und die **Einspeisevergütung** in **Cent pro kWh** ein. Für 0,30 €/kWh gibst du **30** ein. Die Einspeisevergütung ist mit **8** vorbelegt. Prüfe deinen Vertrag. Die DKV-Eingabe bleibt anfangs leer. Ohne DKV-Preis erfasst HA weiterhin die Energie. Ein eingetragener Preis gilt für alle Ladungen dieser Box, unabhängig von der RFID-Karte.
6. Speichere die Einstellungen. Die Auswertung übernimmt sie beim nächsten regulären Wallbox-Abruf. Änderungen am Tarif wirken ab dem ersten Messpunkt mit dem neuen Preis. Bereits verbuchte Energie behält ihren Preis. Zeiträume ohne Preis werden nicht nachträglich bewertet.

### Wo finde ich die Werte?

| Ansicht | Inhalt |
| --- | --- |
| **Laden** | Aktuelle PV- und Netzladeleistung, PV-Anteil, farbiger Balken und Auswertung der laufenden Sitzung |
| **Ladevorgänge** | Klicke den Balken einer seit dem Update erfassten Sitzung an. Die Details zeigen PV-kWh, Netz-kWh, nicht zugeordnete Energie und den geschätzten Mehrertrag. |
| **Energiebilanz** | Wähle Monat oder Jahr und den gewünschten Zeitraum. Die Ansicht zeigt die Energieaufteilung, DKV-Vergütung für den PV-Anteil, entgangene Einspeisevergütung, Mehrertrag und verwendete Tarife. |
| **Geräteseite** | 16 neue Sensoren für Dashboard, eigene Ansichten und Automationen |

Die Sensoren **PV-Ladeleistung**, **Netz-Ladeleistung** und **PV-Anteil** liefern Livewerte. Für **Sitzung**, **Monat** und **Jahr** gibt es jeweils **PV-Energie**, **Netzenergie**, **Energie ohne Zuordnung** und **PV-Mehrertrag**. Die Attribute von **Wallbox Energiebilanz** enthalten die aktuelle Sitzung, bis zu 24 erfasste Monatsberichte und die Jahresberichte. Die Integration ermittelt die Entitäts-IDs über die HA-Registrierung. Eigene Raum- und Gerätepräfixe können bleiben.

### Rechenweg und Grenzen

Die Berechnung setzt einen gemeinsamen saldierenden Hauptzähler mit zwei parallelen Abgängen voraus. Ein Abgang versorgt die KEBA, der andere den Hauszweig mit Huawei EMMA und PV. Der Hausverbrauch hat Vorrang. Der Hausspeicher und weitere Erzeuger dürfen keinen Strom zum gemeinsamen Abzweig liefern, der sonst fälschlich als PV-Ladung zählen könnte.

Bei positivem Netzbezug ist der Netzanteil der Ladung der kleinere Wert aus gesamtem Netzbezug und Wallbox-Leistung. Der Rest gilt als PV-Ladung. Während der Einspeisung stammt die gesamte Wallbox-Leistung rechnerisch aus PV.

| KEBA | Hauptzähler | PV-Ladung | Netzladung | PV-Anteil |
| ---: | ---: | ---: | ---: | ---: |
| 3.000 W | −500 W | 3.000 W | 0 W | 100 % |
| 3.000 W | +1.000 W | 2.000 W | 1.000 W | 66,7 % |
| 3.000 W | +4.000 W | 0 W | 3.000 W | 0 % |
| 0 W | +500 W | 0 W | 0 W | – |

**Beispiel für den Mehrertrag** · 10 kWh PV-Ladung × (30 − 8) ct/kWh = **2,20 €**. Der DKV-Anteil beträgt 3,00 €, die entgangene Einspeisung 0,80 €. Die Rechnung setzt voraus, dass dieser Überschuss sonst eingespeist worden wäre. Netzladung bleibt beim PV-Mehrertrag außen vor. Die tatsächliche DKV-Abrechnung ist maßgeblich.

- **Messprinzip.** HA verteilt die Differenz zweier KEBA-Zählerstände in mWh anhand der gemessenen Leistungen an beiden Intervallenden. Es gilt das Verhältnis der summierten PV-Leistungen zur summierten Ladeleistung. Der zeitliche Versatz der Sensoren und schnelle Leistungswechsel begrenzen die Genauigkeit. Die Live-Aufteilung wird mit dem Wallbox-Status aktualisiert. Der Hauptzähler in der Grafik kann bereits einen neueren Wert zeigen.
- **Messlücken.** Ein Hauptzählerwert älter als 90 Sekunden, ein ausgefallener Statusabruf, ein Neustart oder ein Wechsel der Messquelle kann ein Intervall unbrauchbar machen. Messbare Differenzen ohne verlässliche Aufteilung werden als **Nicht zugeordnet** geführt. Solche kWh erhalten keine PV-Gutschrift. Bei unvollständiger Zuordnung bleibt der Prozentwert für den Zeitraum offen. Bei 0 W gibt es keinen laufenden Prozentwert.
- **Sitzungsende.** Sobald die KEBA eine abgeschlossene Sitzung mit passender Zeit und Energie liefert, ergänzt HA einen fehlenden Rest als nicht zugeordnet. Dazu kann die Energie vor dem ersten erkannten Messpunkt gehören. Bei einem widersprüchlichen Zählerstand erscheint ein Warnhinweis. Vor dem Update abgeschlossene Sitzungen erhalten keine nachträgliche PV-Schätzung.
- **Zeit und Speicherung.** Die HA-Zeitzone bestimmt die Kalendergrenzen. Ein gültiges Intervall über Mitternacht am Monatswechsel wird zeitanteilig aufgeteilt. Messlücken werden dem Monat der Wiederaufnahme zugerechnet, ein Rest aus der KEBA-Historie dem ersten erfassten Sitzungsmonat. Monats- und Jahressummen bleiben unabhängig von den zehn lokal gespeicherten Ladekurven erhalten. Die Speicherung erfolgt mit den Kurven in HA. Bei einem abrupten Stromausfall können die letzten rund zwei Minuten fehlen.

### Tests für Version 0.5

Die Tests verwenden simulierte Messwerte. Für den Test an der eigenen Wallbox vergleiche zuerst die Richtung des Hauptzählers bei Nacht und bei PV-Einspeisung. Prüfe anschließend bei einer DKV-Ladung, ob **PV + Netz + nicht zugeordnet** nach dem Abschluss ungefähr die KEBA-Sitzungsenergie ergibt. Vergleiche den Mehrertrag mit dem obigen Rechenweg.

Für die automatisierten Tests nutze eine getrennte Python-Umgebung mit Home Assistant Core. Die beiden HA-Tests starten eine temporäre Instanz auf dem lokalen Rechner mit simulierter Wallbox. Sie benötigen die freien lokalen Ports 8147 bzw. 8138. Die Browser-Tests benötigen Playwright, Chromium und PyYAML.

```bash
python -m unittest discover -s tests -v
PYTHONPATH=. python tests/ha_smoke.py
PYTHONPATH=. python tests/ha_controls.py
python tests/dashboard_smoke.py
python tests/flow_smoke.py
```

Beide Browser-Tests prüfen die ausgelieferten Karten auf jeweils vier Bildschirmbreiten. Der zweite Test simuliert auch das Ein- und Ausstecken, verschiedene Sitzungszustände, Speicherflüsse, Nachtansicht, reduzierte Bewegung und die manuelle RFID-Auswahl.

## Version 0.4.5 – Stabilere Ladesteuerung und Sitzungsdaten

**Aktualisieren** · Installiere den Teststand in deiner HA-Testumgebung, starte Home Assistant neu und lade das Dashboard im Browser neu. Bestehende Entitäts-IDs und die Zuordnung der drei Energiesensoren bleiben erhalten.

- **Phasenwechsel.** Lehnt die KEBA den Befehl ausdrücklich ab, bricht die Sequenz vor dem Erhöhen des Stroms ab. Das gilt auch bei HTTP 200 mit `acceptStatus: REJECTED`. Ein bereits abgesenktes Stromlimit bleibt bestehen. Bei erfolgreicher, auch leerer REST-Antwort gilt weiter die Wartezeit von höchstens 30 Sekunden nach dem Befehl. Zwei passende Messungen können sie verkürzen.
- **Leerlauf.** Im Normalfall genügt eine Statusabfrage alle 120 Sekunden. Fehlen nach einem Abruf Stromlimit oder PV-Status, versucht HA beim nächsten Leerlaufabruf gezielt, den fehlenden Wert nachzuladen. Bei erneutem Fehler wartet der automatische Leerlaufversuch mindestens 30 Minuten. Eine Bedienaktion oder ein Sitzungswechsel kann die Daten früher aktualisieren. Das Anheben der lokalen Profilgrenzen allein benötigt keinen REST-Aufruf.
- **Ladekurve.** Auch ein aktives Abfrageintervall von 120 Sekunden ergibt eine durchgehende Kurve. Längere Ausfälle bleiben als Lücke sichtbar. Bei `SUSPENDED` ohne Leistungswert zählt die Auswertung eine Pause. HA speichert Änderungen an der Kurve nach etwa zwei Minuten lokal zwischen, auch wenn fortlaufend neue Messpunkte eintreffen.
- **Dashboard.** Die Energieflusskarte reagiert auf Änderungen ihrer eigenen Entitäten. Die Sitzungskarte zeigt bei fehlenden Statusdaten die Unterbrechung an. Ungültige einzelne Strom-, Spannungs- oder Temperaturwerte bleiben unbekannt. Die übrigen Messwerte bleiben nutzbar.
- **RFID und Anmeldung.** Enthält der von der KEBA gelieferte Kartenname den vollständigen Kartencode, wird der Name ausgeblendet. Nach HTTP 401 bei einem Schreibbefehl erfolgt beim nächsten Zugriff eine neue Anmeldung. Der abgelehnte Befehl wird nicht automatisch wiederholt.

### Kurztest an der P40 Pro

1. Prüfe nach dem Neustart das Wattfeld. Bei drei Phasen und 16.000 mA ergibt sich ohne gespeichertes Wattbudget ein Wert von **11.040 W**. Die gemessene Leistung kann im Leerlauf **0 W** betragen.
2. Wähle **PV-Laden** und gib die Ladung wie gewohnt über DKV frei. Teste in einer offenen Sitzung **3.000 W → 11.000 W → 3.000 W**. Erwartet werden **1 × 13 A → 3 × 16 A → 1 × 13 A**. Vergleiche unter Last bei jedem Schritt die Stromwerte L1 bis L3.
3. Drücke **Pausieren** und anschließend **Fortsetzen**. Prüfe, ob dieselbe Sitzung offen bleibt und das vorherige Stromlimit zurückkehrt.
4. Kontrolliere nach dem Ende die Sitzung unter **Ladevorgänge**. Vergleiche die kWh mit der KEBA und prüfe die gekürzte RFID-Anzeige.

### Automatische Tests

Die Tests in [tests/test_keba.py](tests/test_keba.py) laufen ohne Wallbox. Führe im Projektverzeichnis in einer separaten Python-Umgebung mit Home Assistant Core den Befehl `python -m unittest discover -s tests -v` aus. Getestet mit Python 3.13 und Home Assistant Core 2026.1.3. Für die HA- und Browserprüfung wurden KEBA-Antworten und Energiesensoren simuliert. Der Gerätetest dieser Version steht noch aus.

## Version 0.4.4 – Energiefluss mit getrennten Abgängen

Im Dashboard unter **Laden** verzweigt **Energiefluss** hinter dem Hauptzähler in zwei getrennte Abgänge. Der **Huawei-EMMA-Hauszweig** gruppiert PV, Hausverbrauch und Hausspeicher. Die **KEBA-Wallbox** hat einen eigenen Abgang mit Ladeleistung, Phasen und Sitzungsenergie. Die Leitungen zeigen die Richtung des Netzflusses, des rechnerischen EMMA-Zweigs und der Wallbox-Leistung. Der Hausspeicher ist im EMMA-Zweig als Anlage eingezeichnet. **Kompakt** zeigt dieselben Messwerte ohne Leitungen.

Beide Ansichten bieten Lademodus, Wattgrenze, Pause und Fortsetzen. Unter **Phasen, Strom und RFID** stehen die weiteren Ladeaktionen. Die Ansichten **Ladevorgänge** und **Details** zeigen Historie, Diagnose und Wallbox-Einstellungen.

| Energiefluss mit Einspeisung | Kompaktansicht mit Netzbezug |
| --- | --- |
| ![Animierter Energiefluss mit simulierten PV- und Ladeleistungen](dashboards/keba-p40-energiefluss.png) | ![Kompaktansicht mit simulierten Messwerten](dashboards/keba-p40-energie-kompakt.png) |

Unter **Einstellungen → Geräte & Dienste → KEBA P40 → Konfigurieren** gibt es drei Auswahlfelder für die vorhandenen Home-Assistant-Sensoren.

| Feld | Messwert |
| --- | --- |
| PV-Wirkleistung | Aktuelle PV-Erzeugung in W oder kW |
| Hauptzähler am Netzanschluss | Vorzeichenbehaftete aktuelle Leistung in W oder kW |
| Huawei EMMA – Leistung normales Haus | Aktuelle Hausleistung am EMMA-Zweig ohne Wallbox in W oder kW |

Wenn dein Hauptzähler Netzbezug negativ meldet, schalte **Hauptzähler meldet Netzbezug positiv** aus. Die Grafik verwendet anschließend die passende Richtung für Netzbezug und Einspeisung. Der Fluss im EMMA-Zweig ergibt sich rechnerisch aus der Netzleistung abzüglich der gemessenen Wallbox-Leistung. Zeitversetzte Sensorwerte können dort zu kurzzeitigen Abweichungen führen.

Die drei Sensoren liefern die Werte für das Dashboard. Der Hauptzähler erfasst beide Abgänge, während EMMA ihren Hauszweig erfasst.

## Version 0.4.2 – Sparsame Abfragen, Diagnose und Bedienung

Unter **Einstellungen → Geräte & Dienste → KEBA P40 → Konfigurieren** kannst du die Intervalle und das Zeitlimit pro REST-Anfrage einstellen. Die folgenden Werte gelten standardmäßig.

| Abruf | v0.4.1 | v0.4.2 |
| --- | --- | --- |
| Wallbox-Status im Leerlauf | alle 30 s | alle **120 s** |
| Wallbox-Status bei offener Sitzung, einschließlich Ladepause | alle 30 s | alle **15 s** |
| Lastmanagement und PV-Status | jeweils alle 30 s | bei offener Sitzung jeweils etwa alle **60 s**, außerdem bei Einrichtung, Sitzungswechseln und Bedienaktionen |
| Ladehistorie und RFID-Namen | anlassbezogen mit 6-h-Historienabruf als Gegenprobe | anlassbezogen mit 6-h-Historienabruf als Gegenprobe |

Der Statusendpunkt liefert Sitzungsstatus und elektrische Messwerte zusammen. Im Leerlauf reicht dieser eine Abruf. Bei zwei Stunden offener Sitzung pro Tag ergibt das rechnerisch rund **1.380 statt 8.640 reguläre GET-Abfragen**. Bei einem Tag ohne Sitzung sind es **720** Statusabfragen. Einmalige Abrufe, Bedienaktionen, Anmeldung und Wiederholungen kommen jeweils hinzu. Der Sitzungsbeginn wird spätestens beim nächsten Statusabruf erkannt, sofern die Box erreichbar ist.

Der Client erneuert das JWT bei Bedarf kurz vor Ablauf beim nächsten echten Abruf. Bei einem abgelehnten Refresh-Token fällt er auf die Passwortanmeldung zurück. Home Assistant bietet bei abgelehnten Zugangsdaten einen Neuanmeldedialog an. Der REST-Port ist unter **Neu konfigurieren** änderbar.

### Diagnose und zusätzliche Bedienung

- **Laden** zeigt jetzt **Ladesitzung aktiv**, **Wallbox lädt** und die Energie seit Sitzungsbeginn, sofern die KEBA den Startzählerstand meldet. Sitzungsdauer und Kartenname gibt es als eigene Entitäten. Diagnosewerte wie API-Erreichbarkeit, letzter erfolgreicher Statusabruf, Antwortzeit, aktuelles Abfrageintervall, Fehlercode und X2 stammen aus den vorhandenen Abfragen.
- Auf der HA-Geräteseite findest du den Schalter **KEBA-internes PV-Laden**, den **30-Minuten-Boost**, **Stecker entriegeln**, **Kabel dauerhaft verriegeln** und die **LED-Helligkeit**. HA-Strom- und Phasenbefehle setzen voraus, dass die interne KEBA-PV-Regelung ausgeschaltet ist. Die LED-Einstellung wird beim Laden der Entität einmal gelesen.
- Unter **Konfigurieren** kannst du eine bekannte Standard-RFID für den expliziten Teststart hinterlegen. Eine im Dashboard ausgewählte Karte hat Vorrang. Die HA-Aktionen erlauben zusätzlich einen manuellen RFID-Teststart mit eingegebener ID, Pause, Stopp, Fortsetzen, PV-Boost und Entriegeln. Der direkte RFID-Code bleibt auf Admin-Aktionen und die Konfiguration beschränkt.

### Phasenwechsel

Nach einer nötigen Stromabsenkung wartet die Integration wie bisher **10 Sekunden**. Nach dem Phasenbefehl zieht sie die Zielstrom-Einstellung nur dann vor, wenn zwei neue reguläre Messungen nacheinander die gewünschte Phasenzahl anhand von `phaseUsed` und tatsächlich stromführenden Phasen bestätigen. Das setzt voraus, dass die bisherige Phasenzahl unter Last ebenfalls messbar war. Bei Ladepause, Leerlauf, fehlenden oder widersprüchlichen Messungen setzt die Integration nach spätestens **30 Sekunden ab erfolgreichem Phasenbefehl** wie gewohnt den Zielstrom. Für die Abkürzung gibt es keine zusätzlichen Abfragen.

## Version 0.4.1 – Ladepause fortsetzen, RFID-Namen und Monatsübersicht

- **REST und Messwerte.** Der normale Statusabruf bleibt bei **30 Sekunden**. Leseabfragen haben ein Zeitlimit und können nach einer HTTP-401-Antwort einmal mit einem neuen Token wiederholt werden. Ein Fehler beim Abruf des Lastmanagements, des PV-Status oder der Historie lässt die übrigen Statusdaten verfügbar. Bei einem fehlenden Zählerstand zeigt Home Assistant einen unbekannten Wert an. Eine als `SUSPENDED` gemeldete Wallbox zeigt bei fehlender Leistungsangabe weiterhin **0 kW**.
- **Laden fortsetzen.** Unter **Laden → Ladesteuerung** kannst du nach **Laden pausieren** das vorherige Wattziel und Stromlimit wiederherstellen. Dafür muss die ursprüngliche Sitzung noch offen und ihr Stromlimit bei 0 mA sein. Die Integration prüft die Sitzungs-ID einmal beim Tastendruck. Die Freigabe über DKV bleibt bestehen, solange DKV die Sitzung offen hält. **Laden stoppen** beendet die Sitzung. Der Wiederaufnahmewert wird im Arbeitsspeicher gehalten und ist nach einem HA-Neustart nicht verfügbar.
- **RFID-Namen.** Unter **Einstellungen → Geräte & Dienste → KEBA P40 → Konfigurieren** kannst du im Feld **Lokale RFID-Kartennamen** eine Zeile je Karte eingeben, etwa `A1B2C3D4 = Dienstwagen`. Den vollständigen Code bekommst du über die unten beschriebene Admin-Aktion. Lokale Namen haben Vorrang vor den Namen der Wallbox. Das Speichern der Namen benötigt keinen Wallbox-Abruf.
- **Monat nach RFID-Karte.** Unter **Ladevorgänge** stehen Anzahl und kWh je Karte für abgeschlossene Sitzungen mit Start im aktuellen Kalendermonat. Die Monatsübersicht nutzt bis zu **64 Sitzungen** aus demselben Historienabruf. Bei erreichtem Limit innerhalb des Monats oder fehlenden kWh zeigt die Karte einen Hinweis. Sitzungen ohne übermittelte Karte erscheinen unter **Ohne RFID-Zuordnung**.

Für den Gerätetest starte eine Ladung über DKV, setze beispielsweise **3.000 W** und drücke **Laden pausieren**. Drücke bei weiterhin offener Sitzung **Laden fortsetzen** und prüfe das wiederhergestellte Wattziel. Prüfe danach, dass **Laden stoppen** den Fortsetzen-Knopf deaktiviert.

## Version 0.4.0 – Startwerte für Direktladen und PV-Laden

Im automatisch angelegten Dashboard steht unter **Laden → Ladesteuerung** der Umschalter **Lademodus**. Wähle den Modus vor der DKV-Freigabe und warte, bis der Wechsel abgeschlossen ist.

| Lademodus | Startwert |
| --- | --- |
| **Direktladen** | Drei Phasen mit **16.000 mA je Phase**, nominal **11.040 W** bei 230 V. Als Sollwert stehen **11.000 W** im Wattfeld. Auch bei aktiviertem 22-kW-Profil lädt dieser Modus mit dem 11-kW-Limit. |
| **PV-Laden** | Eine Phase mit **6.000 mA**, nominal **1.380 W**. Dieser positive Startwert ermöglicht die Freigabe der Ladung. Nach der Freigabe kannst du den Strom oder die Leistung manuell ändern oder mit **Laden pausieren** auf 0 mA gehen. |

Der Umschalter setzt nur Phasenzahl und Stromlimit. Gib den Ladevorgang anschließend wie gewohnt per DKV-Karte oder Portal frei. Der RFID-Teststart bleibt eine separate Aktion. Die gewählte Einstellung bleibt über einen HA-Neustart erhalten. Im Leerlauf werden die gewählten Startwerte nach Neustart und nach Ende einer Sitzung bei Bedarf erneut gesetzt. Wenn eine Sitzung noch aktiv oder pausiert ist, werden ihr Stromlimit und ihre Phasenzahl beim Neustart nicht überschrieben.

Im Direktladen ist die positive Ladegrenze in HA auf 11 kW festgelegt. Eine manuelle Ladepause bleibt möglich. Innerhalb einer weiterhin autorisierten Sitzung kannst du **Laden fortsetzen** drücken oder **11.000 W** setzen. Beim Upgrade von einer älteren Version ohne Modus bleibt der Modus bis zur ersten Auswahl offen. Dadurch ändert die Installation keine bestehende Ladegrenze.

### Geplant für eine spätere PV-Regelung

- Ein HA-Leistungssensor für verfügbaren PV-Überschuss in Watt.
- Ein zweiter HA-Leistungssensor für den saldierten Netzfluss am Hausanschluss mit Bezug und Einspeisung in Watt.
- Ein optionaler HA-Sensor für den aktuellen Fahrzeug-Akkustand in Prozent. Damit lässt sich später ein Ziel wie **mindestens 50 % bis zum nächsten Morgen** ergänzen.

Die Regelung zum Hoch- und Heruntersetzen der Ladeleistung, die Wartezeit bis zur automatischen Pause und die Entscheidung für eine Nachtladung werden in einem späteren Schritt festgelegt.

## Version 0.3.5 – Watt-Anzeige aus den Wallbox-Daten

Wenn Home Assistant nach einem Neustart oder einer manuellen Phasenwahl noch kein Wattbudget hat, zeigt das Wattfeld die nominale Ladeleistungsgrenze aus Stromlimit und Phasenzahl an. Bei drei Phasen und 16.000 mA sind das **11.040 W**. Die Anzeige funktioniert auch im Leerlauf, wenn die separat gemessene Leistung **0 kW** beträgt. Sobald du ein Wattbudget eingibst, zeigt das Feld wieder den angeforderten Wert.

## Version 0.3.3 – Auswertung je Ladevorgang

Unter **Ladevorgänge** gibt es jetzt ein kWh-Balkendiagramm aus der KEBA-Historie. Klicke einen Balken an, um die Sitzung auszuwählen. Für bereits vorhandene Sitzungen stehen Energie und Durchschnittsleistung aus der KEBA zur Verfügung. Leistungskurven entstehen ab Installation dieser Version.

Unter **Laden → Laufende Sitzung** siehst du die Energie seit Aufzeichnungsbeginn, die geschätzte Lade- und Pausendauer, den Durchschnitt während des Ladens und den höchsten erfassten Leistungswert. Die Kurve zeigt **gemessene Leistung**, **nominales Stromlimit in kW** sowie **erkannte Änderungen der aktiven Phasen**. Das nominale Limit errechnet sich bei 230 V aus der gewählten Phasenzahl und dem gemeldeten Stromlimit. Bei einer Aufzeichnung, die mitten in der Sitzung beginnt, beziehen sich die Messwerte auf den erfassten Abschnitt.

Die Auswertung verwendet die vorhandenen Wallbox-Statusabfragen. Sie benötigt keine zusätzlichen KEBA-REST-Aufrufe. Eine gemessene Ladeleistung ab 0,1 kW zählt als aktive Ladung. Seit Version 0.4.5 gilt als Grenze für eine Messlücke der größere Wert aus 90 Sekunden und dem 1,5-Fachen des aktiven Abfrageintervalls. Bei einem Intervall von 120 Sekunden beträgt die Grenze also 180 Sekunden. Größere Lücken zählen weder als Lade- noch als Pausendauer. Der höchste Wert stammt aus den erfassten Messpunkten. Die aufgezeichneten Kurven bleiben über einen Neustart erhalten. Lokal werden bis zu zehn zugeordnete abgeschlossene Sitzungen aufbewahrt.

Für die Aktualisierung den vollständigen Ordner `custom_components/keba_p40` ersetzen, HA neu starten und das Dashboard im Browser neu laden. Die integrierte Diagrammkarte wird mitgeliefert und braucht keine weitere HACS-Karte.

## Version 0.3.2 – RFID-Teststart

Das automatisch angelegte Dashboard hat unter **Laden** einen Bereich **RFID-Start testen**. Die Auswahl enthält bekannte Karten aus der KEBA-Kartenliste und aus den zuletzt gelesenen Ladevorgängen. Die Einträge zeigen den Kartennamen, falls bekannt, sowie einen gekürzten Code.

1. Fahrzeug anschließen und eine **RFID-Testkarte** auswählen.
2. **Laden starten mit RFID (Test)** drücken. Erst dann schickt die Integration die vollständige ausgewählte Karten-ID als `id` an den lokalen KEBA-Startbefehl.
3. An der Wallbox und später in der Ladehistorie bzw. im DKV-Portal prüfen, ob der Ladevorgang gestartet und der erwarteten Karte zugeordnet wurde. Eine erfolgreiche REST-Antwort bestätigt die Annahme des Befehls. Die Autorisierung und Abrechnung hängen von Wallbox, Firmware und Backend ab.

**Vollständige Kartencodes anzeigen:** Als HA-Administrator unter **Entwicklerwerkzeuge → Aktionen** die Aktion **RFID-Karten und Codes anzeigen** (`keba_p40.list_rfid_cards`) ausführen. Bei mehreren Wallboxen die gewünschte Box auswählen. Die Antwort enthält `code`, gegebenenfalls Name und Status sowie die Quelle `wallbox` oder `session`. Das Dashboard und die Ladehistorie zeigen weiterhin gekürzte Werte. Eine separat ausgeführte Codeabfrage liest die Kartenliste einmal direkt von der KEBA.

## Version 0.3 – Dashboard und Ladehistorie

Version **0.3.1** ergänzt ein automatisch angelegtes Dashboard und reduziert die REST-Aufrufe für die Ladehistorie. Die letzten zehn abgeschlossenen Ladevorgänge sowie eine eventuell laufende Sitzung stehen im Sensor **Wallbox Ladehistorie** zur Verfügung.

Die Historie wird beim Laden der Integration, beim erkannten Sitzungsbeginn und ungefähr 20 Sekunden nach erkanntem Sitzungsende aktualisiert. Der Beginn ergibt sich aus dem Wallbox-Status `sessionActive`. Für Firmware ohne dieses Feld und als Gegenprobe gibt es einen Abruf im Abstand von **sechs Stunden**. Die Erkennung nutzt den normalen Statusabruf der Wallbox. Eine Ladepause oder ein Phasenwechsel löst beim unveränderten Sitzungsstatus keinen zusätzlichen Abruf aus. Die in der Ladehistorie angezeigte Energie einer laufenden Sitzung entspricht dem letzten Historienabruf.

| Anzeige | Datenquelle |
| --- | --- |
| Beginn, Ende, Dauer, Energie, Sitzungs-ID, Status und Beendigungsgrund | `/v2/sessions` |
| RFID-Name oder gekürzte Karten-ID | Sitzungsfeld `tokenId` und Kartenliste `/v2/rfids`, sofern die Box sie liefert |
| Durchschnittsleistung | kWh geteilt durch Sitzungsdauer einschließlich Pausen |
| Aktive Ladephasen | Messwerte der Phasen mit mehr als 0,5 A |
| Angebotener Ladestrom | `meter.currentOffered`, umgerechnet in Ampere |
| Firmware, Modell, Fehlercode und Autorisierungsstatus | Gerätedaten der Wallbox. Zusätzliche Angaben stehen als Attribute an **Wallbox Firmware**. |

Die Dashboard-Entitäten veröffentlichen keine vollständigen RFID-IDs oder Zahlungstoken. Sitzungsdetails bleiben in der Wallbox und werden bei Bedarf gelesen. Wenn DKV bzw. die Firmware keine Karten-ID liefert, bleibt die Zuordnung offen. Die Grafik nutzt die ab Installation von Home Assistant erfassten Leistungswerte. Historische Leistungskurven und Spitzenwerte lassen sich aus den Sitzungsdaten allein nicht rekonstruieren.

### Bedienen im Dashboard

Im Bereich **Ladesteuerung** kannst du ein Wattbudget eingeben, den Strom pro Phase manuell begrenzen, zwischen einer und drei Phasen wählen oder die Ladung pausieren. Während eines automatischen Phasenwechsels zeigt der Statussensor den laufenden Schritt an. Nach **Laden pausieren** kannst du eine weiterhin freigegebene Sitzung mit **Laden fortsetzen** oder einem bewusst neu gesetzten Stromlimit bzw. Wattbudget fortsetzen. Bei DKV erfolgt die ursprüngliche Ladefreigabe weiterhin per RFID-Karte oder DKV-Portal.

### Screenshots aus Home Assistant

Die Screenshots stammen aus einer Cloud-Testinstanz mit simulierten Wallbox-Daten. Die Verlaufsgrafik füllt sich, sobald Home Assistant eigene Leistungswerte aufgezeichnet hat.

![Live-Ansicht mit Bedienelementen, Ladeleistung, Phasenströmen und Gerätediagnose](dashboards/keba-p40-live.png)

![Ladehistorie mit laufender Sitzung, Energie, Durchschnittsleistung und RFID](dashboards/keba-p40-historie.png)

### Dashboard öffnen

Installiere den vollständigen Ordner `custom_components/keba_p40` aus diesem Stand und starte Home Assistant neu. In der Seitenleiste erscheint **KEBA P40** beziehungsweise der benutzerdefinierte Name deiner Wallbox. Pro eingerichteter Box gibt es einen eigenen Eintrag.

Das Dashboard ordnet die Entitäten anhand der festen Integrations-IDs in der HA-Registrierung zu. Standortpräfixe und manuell umbenannte Entitäten werden beim Öffnen berücksichtigt. Ein bereits manuell angelegtes Dashboard kannst du weiterhin nutzen. Für die Verlaufsgrafik muss der Leistungssensor in der HA-Historie erfasst werden.

### Testen an der P40 Pro

- **Laufende Ladung:** Die Live-Leistung und die Anzahl der stromführenden Phasen sollten zur Ladung passen. Die Phasenauswahl zeigt weiterhin den angeforderten Modus. Der angebotene Strom kann vom tatsächlich gezogenen Strom abweichen.
- **Abgeschlossene Sitzung:** Vergleiche nach dem nächsten Abruf die Energie und Zeitangaben mit der KEBA-Oberfläche. Ist ein RFID-Name vorhanden, prüfe die Zuordnung mit einer bekannten Karte.
- **Fehlende Historie:** Bleibt die Karte nach dem ersten Abruf leer, prüfe bei einem bekannten Ladevorgang, ob die Wallbox ein `tokenId` liefert. Der Ladehistorien-Sensor meldet fehlgeschlagene Abrufe als vorübergehend nicht verfügbar. Die Ladesteuerung bleibt separat.

Dashboard, Sitzungsberechnung und Sensoranzeige wurden in Home Assistant Core mit simulierten KEBA-Daten getestet. Die Verfügbarkeit der Sitzungs- und RFID-Felder auf einer DKV-gebundenen P40 Pro bestätigt erst der Gerätetest.

Seit Version 0.4.3 lassen sich externe Leistungssensoren für das Dashboard auswählen. Version 0.5.0 ergänzt die Zuordnung der Ladeenergie und die Tarife.

## Version 0.2 testen

Die in Version 0.2 eingeführten erweiterten Ladegrenzen sind auch in Version 0.3 verfügbar. Der [bisherige Teststand mit Statusanzeige und 0-W-Pause](https://github.com/Lurik84/private_Keba-P40-REST-API-for-HA/releases/tag/v0.1.0) lässt sich separat herunterladen. Beide Stände verwenden dieselbe Integrations-Domain. Installiere sie in derselben HA-Instanz nacheinander und starte HA nach jedem Dateiaustausch neu.

Öffne **Einstellungen → Geräte & Dienste → KEBA P40 → Konfigurieren**. Beide Optionen sind standardmäßig aus.

| Option | Aus | Ein |
| --- | ---: | ---: |
| 22 kW dreiphasig aktivieren | 16.000 mA je Phase, nominal 11.040 W | 32.000 mA je Phase, nominal 22.080 W |
| 20 A einphasig aktivieren | 16.000 mA, nominal 3.680 W | 20.000 mA, nominal 4.600 W |

Der Wattregler passt seinen Eingabebereich an das dreiphasige Profil an. Der manuelle Stromregler berücksichtigt die Grenze des ausgewählten Phasenmodus. Die Optionen gelten unabhängig voneinander. Verwende nur Stromgrenzen, die für Wallbox, Installation und Anschluss freigegeben sind. Wenn du eine Grenze absenkst und das Stromlimit der Wallbox darüber liegt, senkt die Integration es beim Speichern.

## Ladeleistungsgrenze in Home Assistant

Die Entität **Wallbox Ladeleistungsgrenze** nimmt je nach dreiphasigem Profil ein Wattbudget bis 11.040 oder 22.080 W entgegen. Eine PV-Automation setzt den Wert über `number.set_value` und bestimmt, wann der Überschuss stabil genug für eine Änderung ist. Die Integration rundet auf die höchste nominale Ladestufe innerhalb des Budgets ab. Die gerundeten Profilwerte **11.000–11.040 W** entsprechen **16.000 mA dreiphasig**. Mit aktiviertem 22-kW-Modus entsprechen **22.000–22.080 W** analog **32.000 mA dreiphasig**.

- Unter **1.380 W** setzt die Integration das Stromlimit auf **0 mA**.
- Bei **16 A einphasig** liegt der Wechsel auf drei Phasen bei **4.140 W**. Bei **20 A einphasig** vergleicht die Integration die verfügbaren Stufen beider Modi. Bei gleicher Leistung bleibt sie bei der aktuellen Phasenzahl.
- Die Umrechnung verwendet **230 V Nennspannung** und **500-mA-Schritte pro Phase**. Für die tatsächlich gemessene Ladeleistung gibt es den Sensor **Wallbox Leistung** in kW.
- Beim Wechsel auf eine Phase senkt die Integration das Stromlimit bei Bedarf zuerst auf **6.000 mA**. Beim Wechsel auf drei Phasen senkt sie bei Bedarf auf den Zielstrom. Nach dem Absenken wartet sie 10 Sekunden, bevor sie den Phasenwechsel anfordert. Eine bestehende 0-mA-Pause bleibt bis zum Setzen des Zielstroms bestehen. Nach erfolgreicher REST-Antwort wartet sie bis zu 30 Sekunden, bevor sie eine nötige Stromerhöhung vornimmt. Zwei übereinstimmende Messungen unter Last können die Wartezeit verkürzen. Die P40 pausiert beim Umschalten kurz und setzt eine freigegebene Ladung selbstständig fort. Die Wartezeit gibt der Box Zeit zum Umschalten. Falls die Box trotz erfolgreicher Antwort auf der bisherigen Phasenzahl bleibt, kann die tatsächliche Ladeleistung vom Budget abweichen.
- **Wallbox Phasenauswahl** zeigt die zuletzt angeforderte Auswahl für manuelle und automatische Wechsel. Nach einem Neustart dient die gemeldete Phasenzahl als Ausgangswert. Die Attribute `gemeldete_phasen` und `phase_used` zeigen die Rückmeldung der Wallbox. An **Wallbox Strom L1**, **L2** und **L3** siehst du während einer Ladung, auf welchen Phasen tatsächlich Strom fließt.
- **Wallbox Ladesteuerung** zeigt während der Wartezeit „Strom abgesenkt – Phasenwechsel folgt“ oder „Schaltet auf 1 Phase um“ bzw. „Schaltet auf 3 Phasen um“. Danach zeigt der Sensor wieder den Ladezustand der Box. Messwerte und der gemeldete Phasenwert aktualisieren sich, sobald neue Daten vorliegen.
- Die Watt-Entität zeigt das angeforderte Wattbudget oder die nominale Leistung des gewählten Phasenmodus. Nach einem Neustart, nach einer manuellen Phasenwahl und nach einer manuellen Stromänderung berechnet sich die Anzeige aus dem bekannten Stromlimit und der Phasenzahl. Bei einer per Integration ausgelösten Ladepause zeigt sie **0 W**, sobald die Box das Stromlimit akzeptiert. Meldet die Box `SUSPENDED` und es wurde kein Budget gesetzt, zeigt sie ebenfalls 0 W. Ein vorhandenes positives Budget bleibt bei einer extern ausgelösten Pause sichtbar. Die tatsächlich gemessene Leistung steht weiterhin im Leistungssensor.

Der Phasenwechsel **1 → 3 und 3 → 1** wurde an einer **KEBA P40 Pro** mit angeschlossenem Fahrzeug und laufendem Ladevorgang **ID 7** erfolgreich getestet. Der Gerätetest bezog sich auf die bisherige Umschaltlogik mit 10 und 30 Sekunden Wartezeit. Die erweiterten Stromgrenzen sind ein separater Testschritt.

### Nominale Ladestufen im Standardprofil bei 230 V

Das Stromlimit gilt pro Phase. Zwischen 3.680 W (einphasig) und 4.140 W (dreiphasig) ist 3.680 W die höchste verfügbare Stufe innerhalb des Budgets.

| Stromlimit pro Phase (mA) | 1 Phase (W) | 3 Phasen (W) |
| ---: | ---: | ---: |
| 6.000 | 1.380 | 4.140 |
| 6.500 | 1.495 | 4.485 |
| 7.000 | 1.610 | 4.830 |
| 7.500 | 1.725 | 5.175 |
| 8.000 | 1.840 | 5.520 |
| 8.500 | 1.955 | 5.865 |
| 9.000 | 2.070 | 6.210 |
| 9.500 | 2.185 | 6.555 |
| 10.000 | 2.300 | 6.900 |
| 10.500 | 2.415 | 7.245 |
| 11.000 | 2.530 | 7.590 |
| 11.500 | 2.645 | 7.935 |
| 12.000 | 2.760 | 8.280 |
| 12.500 | 2.875 | 8.625 |
| 13.000 | 2.990 | 8.970 |
| 13.500 | 3.105 | 9.315 |
| 14.000 | 3.220 | 9.660 |
| 14.500 | 3.335 | 10.005 |
| 15.000 | 3.450 | 10.350 |
| 15.500 | 3.565 | 10.695 |
| 16.000 | 3.680 | 11.040 |

## Laden pausieren (Suspend)

Der Button **Laden pausieren** setzt `max_available_current` auf **0 mA**. Die Ladung pausiert, und zum Fortsetzen einer weiterhin freigegebenen Sitzung genügt bei der getesteten P40 Pro wieder ein positives Stromlimit ab 6.000 mA. Das geht über den Stromregler oder über die Ladeleistungsgrenze.

Bei einer **DKV-gebundenen Wallbox** erfolgt die Freigabe weiterhin per RFID-Karte oder DKV-Portal. Die Wattsteuerung verwendet Stromlimit und Phasenwechsel. Sie löst keine Ladefreigabe aus.

## REST-API

Die lokale API-Dokumentation findest du unter `https://<WALLBOX-IP>:8443/docs`. Ersetze den Platzhalter durch die Adresse deiner KEBA und passe bei Bedarf den Port an. Verwende die direkte Adresse der Wallbox. Der Client folgt keinen HTTP-Weiterleitungen.

| Zweck | Aufruf |
| --- | --- |
| Anmelden | `POST /v2/jwt/login` |
| Zugriffstoken bei Bedarf erneuern | `POST /v2/jwt/refresh` |
| Zustand und Messwerte abrufen | `GET /v2/wallboxes` mit `Authorization: Bearer <ZUGRIFFSTOKEN>` |

Für die Erneuerung berücksichtigt der Client die vom Gerät gemeldete Gültigkeit. Falls die Angabe fehlt und das Token keine lesbare Ablaufzeit enthält, geht er von 15 Minuten aus.

**Verbindungssicherheit** · Die lokale HTTPS-Verbindung prüft das Zertifikat der Wallbox derzeit nicht. Nutze die Integration nur in einem vertrauenswürdigen Testnetz. Behandle Passwörter, Zugriffstoken und vollständige RFID-Codes vertraulich.

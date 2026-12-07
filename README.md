# Keba-P40-REST-API-for-HA

> **Experimenteller Test-Fork für Home Assistant.** Die Änderungen sind ausschließlich für Tests in einer Testumgebung gedacht und für Produktivsysteme ungeeignet.

Vielen Dank an **CCAndyG** für die ursprüngliche KEBA-P40-Integration. Dieser Fork baut auf seiner Arbeit auf. [Originalprojekt von CCAndyG](https://github.com/CCAndyG/Keba-P40-REST-API-for-HA)

## Version 0.2 testen

Dieser Branch ist der Teststand für die erweiterten Ladegrenzen. Der [bisherige Teststand mit Statusanzeige und 0-W-Pause](https://github.com/Lurik84/private_Keba-P40-REST-API-for-HA/releases/tag/v0.1.0) lässt sich separat herunterladen. Beide Stände verwenden dieselbe Integrations-Domain. Installiere sie in derselben HA-Instanz nacheinander und starte HA nach jedem Dateiaustausch neu.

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
- Beim Wechsel auf eine Phase senkt die Integration das Stromlimit bei Bedarf zuerst auf **6.000 mA**. Beim Wechsel auf drei Phasen senkt sie bei Bedarf auf den Zielstrom. Nach dem Absenken wartet sie 10 Sekunden, bevor sie den Phasenwechsel anfordert. Eine bestehende 0-mA-Pause bleibt bis zum Setzen des Zielstroms bestehen. Nach erfolgreicher REST-Antwort wartet sie 30 Sekunden, bevor sie eine nötige Stromerhöhung vornimmt. Die P40 pausiert beim Umschalten kurz und setzt eine freigegebene Ladung selbstständig fort. Die Wartezeit gibt der Box Zeit zum Umschalten. Falls die Box trotz erfolgreicher Antwort auf der bisherigen Phasenzahl bleibt, kann die tatsächliche Ladeleistung vom Budget abweichen.
- **Wallbox Phasenauswahl** zeigt die zuletzt angeforderte Auswahl für manuelle und automatische Wechsel. Nach einem Neustart dient die gemeldete Phasenzahl als Ausgangswert. Die Attribute `gemeldete_phasen` und `phase_used` zeigen die Rückmeldung der Wallbox. An **Wallbox Strom L1**, **L2** und **L3** siehst du während einer Ladung, auf welchen Phasen tatsächlich Strom fließt.
- **Wallbox Ladesteuerung** zeigt während der Wartezeit „Strom abgesenkt – Phasenwechsel folgt“ oder „Schaltet auf 1 Phase um“ bzw. „Schaltet auf 3 Phasen um“. Danach zeigt der Sensor wieder den Ladezustand der Box. Messwerte und der gemeldete Phasenwert aktualisieren sich, sobald neue Daten vorliegen.
- Die Watt-Entität zeigt das zuletzt erfolgreich gesetzte Budget. Nach direkter Änderung am Stromregler zeigt sie die nominale Leistung des gewählten Phasenmodus, etwa **11.040 W** bei **16.000 mA** und drei Phasen. Bei einer per Integration ausgelösten Ladepause zeigt sie **0 W**, sobald die Box das Stromlimit akzeptiert. Meldet die Box `SUSPENDED` und es wurde kein Budget gesetzt, zeigt sie ebenfalls 0 W. Ein vorhandenes positives Budget bleibt bei einer extern ausgelösten Pause sichtbar. Die tatsächlich gemessene Leistung steht weiterhin im Leistungssensor.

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

Hier noch die Basic Infos was passiert, falls jemand mehr Infos benötigt.....

Die Beschreibung der REST API ist auf jeder Wallbox selbst über folgenden Link zu erreichen:
  - https://192.168.XXX.XXX:8443/docs#/V2_WALLBOX/post_v2_wallboxes


Befehl zur Abfrage des Tokens. Er ist immer nur 15minuten Gültig!
  - curl -X POST "https://192.168.XXX.XXX:8443/v2/jwt/login" -k -H "Content-Type: application/json" -d "{\"username\":\"admin\", \"password\":\"PASSWORT\"}"

Hier der genutzte GET Befehl zur Abfrag der Werte von der Wallbox:
  - curl -X GET "https://192.168.XXX.XXX/v2/wallboxes" -k -H "Authorization: Bearer <TOKEN_AUS_VORNGEGANGENER_ABFRAGE>

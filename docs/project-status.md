# Projektstatus – SAT / Junkers ZWR 18-7 KE

Stand: 29.11.2026. Dieses Dokument ist der aktuelle Wiedereinstiegspunkt; [project-concept.md](project-concept.md) bewahrt das ursprüngliche Konzept. Historische Messergebnisse unten stammen aus der bisherigen Chat-Auswertung, nicht aus einer erneuten Analyse in diesem Commit.

## Ziel und Rahmen

Mehrzonen-Raumregelung ohne privilegierten Referenzraum; unabhängige Solltemperaturen der FRITZ!DECT 301; perspektivisch frei zugeordnete externe Raumtemperatursensoren. SAT als Grundlage weiterentwickeln, vorhandene Mechanismen zuerst verstehen; möglichst kleine, versionierte Änderungen. Therme behält interne Brennerregelung, Warmwasservorrang und Schutzfunktionen. Keine Änderung der Gerätegrenzen durch den Heizregler.

## Anlage und erprobter Softwarestand

- Junkers ZWR 18-7 KE (Heizwert-Kombitherme, Heatronic 3); 18 kW Nennleistung; beobachtete minimale Brennermodulation 50 %, ungefähr 9 kW Mindestleistung. Konfigurierte Heizleistungsbegrenzung `burnmaxpower=37` (nicht mit tatsächlicher Modulation gleichsetzen), `heatingtemp=68 °C`, Warmwasser 55 °C, Brennersperrzeit 3 min. Kein gemeldeter Rücklauf oder `burnminpower`.
- CR100 im Wohnzimmer, bisherige Regelung raumgeführt; vier FRITZ!DECT-301-Entitäten ohne gemeldete Ventilposition. Home Assistant auf Raspberry Pi, EMS-ESP 3.9.1 (Eigenbau), MQTT Nested, Basistopic ems-esp; SAT Rooms-only, Hersteller Other, PID automatisch; PWM im ersten Test nicht aktiviert, maximale SAT-Anforderung ursprünglich 55 °C. Aktuelle Einstellwerte bei neuen Versuchen prüfen.
- Basis SAT 5.1.0, privates Repository, Branch ems-development. EMS-Patch: d19c5ba8803e81093dba83e0f4f5da6575314a64; Bereinigung: e518557c3d0663367f105a5761b5ca3a4f3cd56a. Letztere noch nicht an der Anlage getestet; keine neue Regelungslogik.
- `selflowtemp` und `selburnpow` müssen beim Einschalten dieser Therme nach bisherigen Versuchen beide gesetzt werden; bei Heizanforderung Leistung aus bestehendem `burnmaxpower`, bei Abschaltung beide auf 0. Regelmäßig wiederholen; separater Offset 0/1 in UBASetPoints (0x1A) funktioniert. CR100 sendet beim Abschalten drei Datenbytes 00 00 00. Der Patch unterbindet Schreibzugriffe auf burnmaxpower und heatingtemp und setzt selburnpow nur bei explizit inaktiven Warmwasserstatusfeldern. Die Warmwasser-Einstellfunktionen selbst bleiben vorhanden. Kein Nachweis eines atomaren Übergangs oder eines sicheren Ausfallbetriebs.
- Kommunikationsprobleme (fehlerhafte Echo-Telegramme, fehlgeschlagene Abschaltbefehle) besserten sich durch TX-Modus EMS+. Zuletzt gemeldete Zähler: Rx 379860 erfolgreich / 176 fehlgeschlagen, Tx-Lesen 3649 / 12, Tx-Schreiben 16665 / 0, MQTT 86387 / 0. Vorläufig akzeptiert; nicht gleichbedeutend mit garantiertem Ausfallverhalten.
- Erprobung: Simulation, manuelle EMS-Befehle, anschließend aktiver SAT-Betrieb über Nacht. Warmwasserentnahme und manuell getriggerte Komfortladung (kurz Hahn öffnen, dann schließen, keine eigentliche Entnahme) funktionierten in den beobachteten Fällen. CR100 nicht parallel als aktiven Regler betreiben.

## Befunde des Nachtversuchs (29.11.)

Vergleich 00:00–10:38 mit CR100 an den drei Vortagen laut bisheriger CSV-Auswertung:

| Messgröße | CR100 (26./27./28.11.) | SAT (29.11.) |
|---|---|---|
| Heizstarts (Zähler) | 8 / 5 / 5 | 101 |
| Heizbrennerlaufzeit | 138 / 128 / 125 min | 168 min |
| Median vollständiger reiner Heizzyklen | 13,7 / 25,3 / 14 min | 30 s |
| Pumpenlaufzeitanteil | 25,5 / 23,1 / 21,9 % | 85,1 % |

Kälte und andere Solltemperatur-/Nutzungsprofile machen einen Effizienzvergleich derzeit nicht belastbar. Pumpenlaufzeit und Taktzahl sind unabhängig davon inakzeptabel. Sehr flache Vorlauftemperaturabfälle nach kurzen Brennerläufen bei laufender Pumpe legen fehlende hydraulische Wärmeabnahme nahe (vermutlich geschlossene Ventile; ohne Durchflussmessung kein Beweis). SAT fordert teilweise auch bei gemeldeter Solltemperatur aller Räume weiter Wärme an. Die hohe Mindestleistung und die unabhängigen Ventilregler müssen berücksichtigt werden.

SAT `requested_setpoint` (Bedarf) ist nicht die tatsächlich gesendete Stellgröße. EMS-Log 29.11., 00:41–00:45: Befehle an EMS-ESP 55 → 54 → 56 … 61 °C, Boiler-Rückmeldung folgt; damit ist für diesen Zyklus die Steigerung schon auf der Befehlsseite belegt. Ein früherer Zyklus stieg bis 68 °C bei sinkendem requested_setpoint. Ursache im SAT-Code noch zu klären; keine vorschnelle Zuschreibung an die Therme oder einen bestimmten Algorithmus.

## Codeanalyse 29.11.: Hersteller

Untersuchte Basis: e518557c3d0663367f105a5761b5ca3a4f3cd56a. Alle 18 Herstellerklassen unter `custom_components/sat/manufacturers/` definieren lediglich friendly_name; `manufacturer.py` ordnet ihnen OpenTherm-Member-IDs zu. Keine vollständigen modell- oder herstellerspezifischen Regelungsprofile in diesen Klassen.

- `config_flow.py:530–562`: Herstellerauswahl; Vorschlag per Member-ID. `entry_data.py:135–136`: gespeicherte Auswahl. `coordinator/__init__.py:104–111,398–404`: Auflösung und Fallback. EMS-Adapter liefert member_id=None.
- `coordinator/__init__.py:336–346`: Ideal, Intergas, Geminox, Nefit unterstützen laut Basisimplementierung keine Modulationsmessung. EMS überschreibt supports_relative_modulation=True, daher hier ohne Auswirkung.
- `heating_control.py:697–698`: Geminox-Sonderfall, interner Modulationssollwert mindestens 10 %; unser EMS-Patch unterbindet Änderungen der konfigurierten Brennerleistung.
- `coordinator/mqtt/opentherm.py:204–207,265–279`: Ideal/Intergas/Nefit MI=500, Immergas Begrenzung auf 80 % über TP=11:12. Nur im betreffenden OpenTherm-MQTT-Adapter.
- `sensor.py:804–823`: Hersteller als Diagnoseentität.
- In den geprüften Kernmodulen demand_control.py und pwm.py keine Herstellerreferenzen. Code-Suchindex lieferte keine Treffer; Untersuchung durch direktes Lesen der relevanten Module, nicht garantierter vollständiger Volltextscan des gesamten Repositories.

Entscheidung: Other vorerst beibehalten, keine künstliche Wahl Worcester oder Nefit. Wenn später nötig, technische Geräteparameter statt pauschaler Herstellerprofile modellieren. Herstelleranalyse begründet keinen funktionalen Patch.

## Backlog / nächste Schritte

1. PWM und Taktregelung untersuchen: Aktivierung/Deaktivierung, Abhängigkeit von fehlender Mindestmodulation und deaktivierter Modulationssteuerung; Zyklen pro Stunde und Brennersperrzeit.
2. Dynamische Vorlaufsollwerterhöhung nachvollziehen: requested_setpoint → tatsächlich ausgegebener setpoint → EMS-Befehl, Grenzen und Rückkopplung.
3. Wärmebereitstellungsstrategie passend zu hoher Mindestleistung entwickeln, Brennerstarts und Pumpenlaufzeit reduzieren; bei Bedarf hydraulische Wärmeabnahme aus Temperaturgradienten abschätzen. Bestehende SAT-Algorithmen bevorzugt nutzen, erst danach gezielt erweitern.
4. Ausfallsicherheit (HA/MQTT/ESP-Ausfall, veraltete Daten, Rückkehr zum CR100, Frostschutz) vor unbeaufsichtigtem Betrieb klären. Bei unsicherem Betrieb auf Herstellerregelung zurückwechseln.
5. Externe Raumtemperatursensoren, individuelle Reglerparameter und reine Maximumsbildung bei Bedarf ergänzen; später vergleichbare Energie- und Komfortmessung.

## Arbeitsweise

Git ist die Quelle für Code und Dokumentation. Alte Implementierungen nicht auskommentieren. Funktionale Änderungen und Refactoring in getrennten Commits. Zunächst Analyse und gemeinsame Entscheidung, dann kleine Implementierung mit Tests; Deployment durch Nutzer via git pull und Übertragung der Integration auf Home Assistant, Neustart. Keine Zugangsdaten oder persönlichen Rohdaten committen. Deployment-Skript noch offen. Upstream-Updates nicht ungeprüft auf die Anlage übernehmen.

## PWM- und Stellgrößenanalyse (29.11.2026)

Entwicklungsvorgabe (Nutzer): Eine spätere Rückgabe an SAT ist wünschenswert, aber nicht zwingend. Standardverhalten anderer Geräte bewahren. Die bereits erprobten EMS-Sonderbefehle und die Sperren für burnmaxpower/heatingtemp sind aktuell global im EMS-Adapter; künftig ausdrücklich auf das ausgewählte Modell Junkers ZWR 18-7 KE beschränken. Generische Taktverbesserungen nicht unnötig an einen Hersteller koppeln. Kleine optionale Geräteprofile statt großer neuer Architektur. Bestehende Installationen ohne Auswahl müssen Upstream-Standard behalten; lokale Testanlage muss beim Wechsel ausdrücklich das Profil auswählen, bevor aktive Regelung erlaubt wird.

### Verifizierte Codebefunde (SAT 5.1.0, Branch ems-development)

- heating_control.py:190–191,272–276: PWM wird erzwungen, wenn force_pulse_width_modulation gesetzt ist oder das Gerät keinen Vorlaufsollwert unterstützt. Andernfalls wird PWM in jedem Regelzyklus bei requested_setpoint >= config.limits.maximum_setpoint deaktiviert.
- heating_control.py:339–405; pwm.py:298–306: automatische Aktivierung bei klassifiziertem OVERSHOOT eines kontinuierlichen Zyklus oder 60 s anhaltender Überschreitung des höchsten Bedarfs der letzten 300 s um mindestens 3 K bei laufender Flamme. Warmwasser und 300 s danach sperren die laufzeitbasierte Erkennung. Klassifizierte PWM-UNDERHEAT-Zyklen und weitere Laufzeitbedingungen (anhaltende Untertemperatur bzw. Sättigung) können PWM wieder deaktivieren, sofern nicht erzwungen.
- cycles/tracker.py:58–100,114–129: mindestens drei Samples während aktiver Flamme nötig, Abschaltsample wird nicht in die Metriken übernommen. cycles/classifier.py: continuous vergleicht Vorlauf gegen tatsächlichen control_setpoint, nicht den Bedarf. Kurze Zyklen können mangels Samples oder erst nach Abschaltung sichtbarer Spitzen übersehen werden. Keine generelle Erkennung von kurzen kontinuierlichen Brennerzyklen allein anhand der Dauer. SHORT_CYCLING im PWM-Klassifikator führt in PWM.on_cycle_end nicht zu einer Anpassung.
- pwm.py:58–66,188–284,308–384: 180 s untere ON-Zeit, nominelle Periode 3600/cycles_per_hour (Standard 4 = 900 s, alternativ 3 = 1200 s bei Radiatoren); variable Perioden. Duty = clamp((requested_setpoint - base_offset)/(effective_on_temperature - base_offset), 0, 1), Ersatz für nicht gelernte effektive Temperatur ist aktueller Vorlauf, Nenner mindestens 1 K; Radiatoren base_offset 27.2 °C. Floor wird nach 180 s Flammenlauf innerhalb einer PWM-ON-Phase gelernt. Begrenzung zählt PWM-ON-Starts, nicht physische Brennerstarts. Therme kann innerhalb einer ON-Phase intern erneut takten. Bei Flammenverlust wird der Lernzustand der Phase zurückgesetzt, nicht sofort die ON-Phase beendet. Die ON-Mindestdauer ist keine garantierte Brennerlaufzeit.
- heating_control.py:535–613: PWM OFF sendet MINIMUM_SETPOINT (EMS übersetzt zu 0). PWM ON: bei Flamme aus Referenz Rücklauf oder Vorlauf + 18 K (Standard), begrenzt auf Maximalanforderung; nach Zündung 20 s Hold, danach Stellgröße = Vorlaufist - 1 K (Standard), ohne abschließende Maximalbegrenzung an dieser Stelle. Dieser Mechanismus erklärt das beobachtete Nachlaufen der Solltemperatur in PWM plausibel. Continuous: heating_control.py:625–684, Vorlauf - 2 K als dynamische Untergrenze unter bestimmten Bedingungen; bei nicht steigendem Bedarf keine Erhöhung über vorherige Stellgröße. Daher starke Evidenz für PWM-Suppression als Ursache der beobachteten Rampe, aber PWM-Attribute fehlen im historischen CSV, exakter Modus pro Zeitpunkt noch nicht direkt nachgewiesen.
- heating_control.py:685–690: deaktivierte Modulationssteuerung verhindert nur die Berechnung des Modulationssollwerts, nicht PWM-Aktivierung. Fehlendes burnminpower verhindert PWM nicht direkt; Leistungssensor bleibt mangels Daten nicht verfügbar. PWM regelt in ON-Phasen über Vorlaufsollwert und setzt bei unterstützten Geräten zusätzlich Modulationsbegrenzung; dies ist bei unserem Profil bewusst gesperrt.
- config_flow.py:784–800,833–835,859–887: cycles_per_hour für Heizkörper 3 oder 4; force_pulse_width_modulation und Suppression-Parameter in UI nur für MQTT_OPENTHERM, SERIAL, SIMULATOR (nicht EMS). Intern gilt die Force-Option unabhängig vom Gateway. climate.py:73,294–301: Dienst sat.pulse_width_modulation enabled=True aktiviert PWM manuell, erzwingt sie aber nicht dauerhaft gegen die automatische Deaktivierung. Kein Eingriff in HA-Konfigurationsdateien nötig bzw. empfohlen.

### Erneute CSV-Auswertung

history(5).csv, 29.11. 00:00–10:38 lokale Zeit; Zustandsdaten zeitlich zusammengeführt (letzten Zustand fortgeschrieben), vollständige on→off-Intervalle ohne gemeldete Warmwasseraktivität/Ladung. 99 vollständige reine Heizbrennerzyklen, davon 69 <=60 s. 30 dieser 69 durchgehend requested_setpoint=55 °C; maximale Anforderung insgesamt ca. 275 min. Beispiel 03:01:56 (48.8 °C, Brenner an), 03:02:06 (56.5 °C, an), 03:02:16 (67.2 °C, aus), Soll 55 °C. Überschwingen erst im Abschaltsample sichtbar. Die genaue Modus-Historie ist nicht im CSV enthalten; SHORT_CYCLING-Diagnose ist ein Indiz für zeitweise PWM, nicht für dauerhaft aktive PWM.

### Empfohlene nächste Umsetzung (noch offen, keine Änderung der Regelung in dieser Analyse)

1. Bestehenden Junkers-Patch opt-in machen, Standardpfad des EMS-Adapters anhand Upstream wiederherstellen und beide Pfade testen. Modellauswahl in der UI auch für bestehende Einträge erreichbar machen; nicht stillschweigend zurückmigrieren. Getrennte Commits.
2. Steuerungsdiagnostik: tatsächlicher control_setpoint, PWM enabled/phase/ON-OFF-Zeiten, Grund für Moduswechsel; damit CSV-Verlauf nachvollziehbar. Bestehende Attribute zunächst nutzen. Keine Zugangsdaten/Rohdaten ins Repo.
3. Taktregelung: automatische PWM darf bei nachgewiesenem häufigem internem Takten nicht allein wegen gesättigter Bedarfsanforderung ständig deaktiviert werden. Zunächst als gezielt wählbare Betriebsstrategie mit Upstream-kompatiblen Defaults; force PWM allein ist kein vollständiger Fix. Prüfen, ob vorzeitiges Flammenende bei weiterhin bestehender Anforderung eine echte OFF-Phase auslösen sollte, statt weitere interne Starts innerhalb ON zuzulassen. Echte Brennerstarts statt nur PWM-Perioden überwachen. PWM-Stellgröße im neuen Modus sinnvoll begrenzen; keine pauschale Erhöhung der Gerätegrenzen. Keine festen Grenzwerte ohne Prüfung.
4. Testfälle für hohe Bedarfsanforderung mit kurzem Brennerlauf, keine Wärmeabnahme, hohe echte Last, Warmwasservorrang, Neustart/Ausfall und unveränderte Standardgeräte. Ziel: wesentlich weniger tatsächliche Starts und Pumpenlaufzeit bei akzeptabler Raumregelung. Kein unbeaufsichtigter Betrieb, solange Ausfallverhalten nicht abgesichert.

## Geräteprofil implementiert (29.11.2026)

Commit [87b223c](https://github.com/Johannes-Schall/SAT-Junkers-ZWR-18-7-KE/commit/87b223c45fd3562cd3afc3c40ee49eb4bfe1de66). Option `ems_boiler_model` in den allgemeinen Einstellungen, nur bei MQTT_EMS. Werte `default` (Upstream-Verhalten) und `junkers_zwr_18_7_ke` (bisheriger erprobter Sonderpfad). Kein Herstellerwechsel, keine Migration, keine Änderung von PID/PWM. Die Standardimplementierung einschließlich der Leistungs- und Temperaturgrenzen-Schreibbefehle ist wiederhergestellt. Unbekannte oder fehlende Auswahl aktiviert nicht den Junkers-Patch. Die ursprüngliche Geräteauswahl ist weiterhin unabhängig davon. Die lokalen Sonderbefehle werden nur im ausgewählten Modell ausgeführt; Warmwasserstatus muss für selburnpow explizit inaktiv sein. Ergänzte Tests für Profil, Befehle, Release, Grenzen, DHW, ungültige/fehlende Daten und UI. Alle vorhandenen Übersetzungssprachen um Feld und Beschreibung ergänzt. GitHub-Pytest-Workflow [46260739492](https://github.com/Johannes-Schall/SAT-Junkers-ZWR-18-7-KE/actions/runs/46260739492) gestartet; Ergebnis beim Verfassen noch offen. Kein Deployment auf der Anlage.

**Wichtig beim ersten Deployment:** Die bisher lokal global gepatchte Installation hat noch keinen Profileintrag. Vor Neustart/Wechsel EMS-ESP-Schreibzugriffe sicher unterbinden und SAT in Simulation halten; nicht mit dem neu eingeführten Standardpfad aktiv starten. Nach dem Update unter SAT → Konfigurieren → Allgemein das exakte Thermenmodell Junkers ZWR 18-7 KE wählen, Maximalen Sollwert (SAT) auf 68 °C setzen, speichern und Auswahl überprüfen. Geräteeinstellung heatingtemp=68 °C und burnmaxpower=37 unverändert lassen. Erst nach erfolgreichem Teststatus und bei beaufsichtigtem Versuch mit CR100 nicht parallel regelnd Schreibschutz/Simulation aufheben. Kein unbeaufsichtigter Betrieb ohne geklärte Ausfallsicherheit. Der SAT-Maximalwert begrenzt derzeit die Bedarfsanforderung, nicht garantiert alle PWM-Stellgrößen.

## Erkenntnisse aus der CR100-Regelung / nächste Strategie

Vorherige Chat-Auswertung der CR100-Historie (nicht erneut berechnet in diesem Commit): 79 vollständige Heizanforderungen, jeweils Start bei 75 °C (Therme begrenzt auf 68 °C); bei 67 davon erste Änderung nach etwa 120–130 s; häufig fallende Vorlaufanforderung, Median des letzten Sollwerts 51 °C, Median Anforderungsdauer 9 min, Median Pause 20 min. Pausen häufen sich bei Vielfachen von zehn Minuten. Exakte interne CR100-Algorithmen unbekannt; diese Beobachtungen sind keine nachgewiesene kausale Regelstrategie.

Zu prüfende Prinzipien: eigene Startphase mit höherem Vorlauf innerhalb der zulässigen Grenzen, anschließend bedarfsgeführte Absenkung; bewusste vollständige Anforderungspausen einschließlich Pumpennachlauf statt kontinuierlicher Heizfreigabe; echte Brennerstarts statt nur PWM-ON-Phasen zählen; ggf. bei vorzeitigem Brennerende Pause einleiten. Höherer zulässiger SAT-Bedarf (55 → 68 °C) kann längere Heizzyklen ermöglichen und die Häufigkeit der PID-Sättigung verändern, löst aber geschlossene Ventile und den fehleranfälligen PWM-Übergang nicht allein. Keine Änderung der Thermengrenze. Die Wirkung muss unter vergleichbaren Lastbedingungen gemessen werden. Als nächster Code-Schritt: PWM-Optionen für EMS und Stellgrößenbegrenzung prüfen, dann die automatische Taktstrategie gezielt verbessern. Keine bloße Herstellerabhängigkeit für generische Verbesserungen.

## PWM-Konfiguration und Stellgrößengrenze implementiert

- Geräteprofil-Tests (87b223c, 2b89863) bestanden in beiden HA-Testumgebungen.
- d425bbf: Erweitert PWM-Optionsschema auf MQTT_EMS (force PWM, flame-off offset, suppression delay, suppression offset). Keine Freigabe zusätzlicher Modulations-/Verbrauchsoptionen, keine geänderten Standardwerte. Test für EMS-Optionsflow.
- 4dd82c7: Begrenzung der berechneten PWM-Stellgröße direkt nach _compute_pwm_control_setpoint auf config.limits.maximum_setpoint. Auch zurückgehaltene Stellgrößen bei Zündung oder fehlenden Messwerten werden begrenzt; OFF-Sollwert bleibt unverändert. Allgemeingültig, nicht nur Junkers. Regressionstests für oberhalb/unterhalb der Grenze, Zünd-Hold und OFF. Kontinuierlicher Modus ist bewusst nicht geändert und kann über seinen Offset-Pfad weiterhin höhere Werte berechnen (bei Bedarf separat korrigieren). Die Gerätegrenzen werden beim Junkers-Profil weiterhin nicht beschrieben.
- CI: [Testlauf 46262110533](https://github.com/Johannes-Schall/SAT-Junkers-ZWR-18-7-KE/actions/runs/46262110533) zum Code-Commit beim Dokumentieren noch laufend.

### Nächster beaufsichtigter Versuch

Erst nach grünem CI. Vor Deployment EMS-ESP-Schreibschutz, SAT-Simulation. Modell Junkers ZWR 18-7 KE wählen und verifizieren, SAT-Maximalsollwert 68 °C, zunächst übrige Parameter unverändert lassen. PWM erzwingen separat testen, damit die Wirkung der erhöhten Grenze nicht mit dem PWM-Wechsel vermischt wird. Bei unerwarteten Starts, fehlender Abschaltung oder anhaltender Taktung Versuch abbrechen; CR100 als Rückfall. Keine Veränderung von heatingtemp, burnmaxpower, Geräteschutzfunktionen. Aufzeichnen: requested_setpoint, control_setpoint (climate.setpoint), pulse_width_modulation_enabled, pulse_width_modulation_state, pulse_width_modulation_duty_cycle, pulse_width_modulation_effective_on_temperature, valves_open, boiler selflowtemp/curflowtemp/selburnpow/curburnpow, Flamme/Pumpe/Heizstatus, Warmwasseraktivität, Zähler Heizstarts sowie Raum-Soll/Ist. HA-Verlaufs-CSV exportiert nicht notwendigerweise Attribute, daher diese gezielt als Sensoren/Diagnostik erfassen. Noch keine automatische Taktstrategie geändert; kein unbeaufsichtigter Betrieb vor geklärtem Ausfallverhalten.

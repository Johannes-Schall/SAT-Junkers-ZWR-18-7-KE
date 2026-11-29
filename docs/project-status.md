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

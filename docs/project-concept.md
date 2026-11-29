# Bedarfsgeführte Mehrzonen-Heizungsregelung mit Home Assistant, EMS-ESP und SAT

**Stand:** 28.11.2026  
**Status:** Historischer Konzeptstand vor dem ersten Versuch. Aktueller Stand und nächste Schritte: [project-status.md](project-status.md).  
**Zweck:** Fortführbare Projektdokumentation für weitere Entwicklung, Tests und spätere Gespräche, auch nach einer Komprimierung des Chat-Kontexts.

> **Leseschlüssel:** Dieses Dokument konsolidiert die bisherigen Projektgespräche. Die Angaben zur SAT-Implementierung stammen aus der dortigen Quellcodeanalyse des Tags `5.1.0`. Sie wurden bei der Erstellung dieses Dokuments nicht erneut gegen das Repository geprüft. Insbesondere versionsabhängige Aussagen, konkrete MQTT-Felder, Zeitgrenzen und Sicherheitsfunktionen sind vor ihrer praktischen Verwendung zu verifizieren. Es liegen noch keine Testergebnisse für die konkrete Heizungsanlage vor.

## 1. Projektziel und aktueller Beschluss

Die Vorlauftemperatur einer Gasetagenheizung soll sich am Wärmebedarf aller tatsächlich zu beheizenden Räume orientieren, statt ausschließlich an der Raumtemperatur im Wohnzimmer. Jeder Raum soll unabhängig von den übrigen Räumen seine Solltemperatur erreichen können, auch wenn das Wohnzimmer bereits warm ist oder gerade nicht genutzt wird.

Das ursprünglich entworfene Software-Artefakt verhält sich am Ausgang wie ein modulierender Raumtemperaturregler für die Gastherme. Am Eingang verarbeitet es beliebig viele Heizzonen. Jede Zone hat einen eigenen Regler und einen frei zuordenbaren Temperatursensor. Die größte Vorlauftemperaturanforderung gewinnt.

**Aktuell beschlossener Weg:** Zunächst die bestehende Open-Source-Integration **SAT (Smart Autotune Thermostat)** mit möglichst geringem Aufwand ausprobieren. Eine begrenzte Erfüllung unserer Anforderungen ist für diesen ersten Schritt akzeptabel. Falls sich SAT in der Praxis bewährt, kann es gezielt erweitert oder geforkt werden. Eine vollständige Eigenentwicklung wird zunächst zurückgestellt, nicht ausgeschlossen.

Der ursprüngliche Entwurf bleibt als Referenz erhalten. Die Anforderungen sollen nicht stillschweigend an die bestehenden Funktionen von SAT angepasst werden. Abweichungen werden bewusst akzeptiert, getestet oder später behoben.

## 2. Vorhandene Anlage und Infrastruktur

| Komponente | Stand / Eigenschaft |
|---|---|
| Wärmeerzeuger | Gasetagenheizung mit Heizungs- und Trinkwarmwasserbereitung (Durchlauferhitzer/Kombitherme; genaue Modellbezeichnung noch nicht dokumentiert). |
| Zentraler Raumregler | Bosch/Junkers CR100, installiert im Wohnzimmer. |
| Heizflächen | Heizkörper in der Wohnung; Anzahl und hydraulische Konfiguration noch nicht dokumentiert. |
| Heizkörperthermostate | AVM FRITZ!DECT 301 an allen Heizkörpern. |
| Ventilstellung | Wird von den FRITZ!DECT 301 in der vorhandenen Home-Assistant-Integration nicht bereitgestellt. |
| EMS-Gateway | EMS-ESP an der Busleitung; Lesen des Datenverkehrs und Schreiben auf den Bus wurden bereits erfolgreich getestet. |
| Smart-Home-Zentrale | Home Assistant auf einem Raspberry Pi. |
| Anbindung | EMS-ESP sowie die EMS-Geräte CR100 und Gastherme sind bereits über MQTT in Home Assistant eingebunden. |
| Externe Raumtemperatursensoren | Frei zuordenbare Sensoren sind ein Ziel; konkrete Geräte und Zuordnungen sind noch nicht erfasst. |
| Außentemperatur | Für SAT wird eine geeignete Datenquelle benötigt; noch auszuwählen. |

### 2.1 Problem der bestehenden Regelung

Der CR100 verwendet die Temperatur im Wohnzimmer als maßgebliche Regelgröße. Das führt zu zwei unerwünschten Effekten:

- Das Wohnzimmer muss als Referenzraum warm gehalten werden, selbst wenn es gerade nicht genutzt wird.
- Andere Räume erhalten unter Umständen zu wenig Wärme, wenn das Wohnzimmer seinen Sollwert bereits erreicht hat und der CR100 seine Vorlaufanforderung reduziert oder beendet.

Smarte Heizkörperthermostate allein lösen das Problem nicht: Sie können lokal die Wärmeabgabe begrenzen, aber ohne zusätzliche zentrale Regelung nicht zuverlässig eine höhere Vorlauftemperatur anfordern.

### 2.2 Noch zu erfassende Anlagendaten

- Modell, Firmware bzw. Gerätekennung der Gastherme und EMS-ESP-Version.
- Aktuelle CR100-Regelungsart (`Raum-Vorlauf` oder `Raum-Leistung`) und relevante Einstellungen.
- Minimale und maximale Brennerleistung, maximal zulässige Vorlauftemperatur, Heizleistungsbegrenzung.
- Mindestvolumenstrom, Überströmventil bzw. andere hydraulische Sicherstellung des Pumpenbetriebs bei geschlossenen Ventilen.
- Art der Warmwasserbereitung, Komfort-/Warmhaltefunktion und gegebenenfalls Speicherladung.
- Home-Assistant-Version, MQTT-Basistopic, Datenformat und konkrete Entitäten.
- Räume, Heizkörper, zugehörige `climate`-Entitäten, Temperatursensoren und deren Meldeintervalle.

## 3. Funktionsweise der bisherigen EMS-Regelung

Der CR100 kommuniziert bidirektional über einen Zweidrahtbus (EMS/EMS 2, abhängig von der Anlage), der auch die Spannungsversorgung des Raumreglers übernimmt. Er kann bei raumtemperaturgeführter Regelung je nach Konfiguration entweder einen Vorlauftemperatursollwert oder eine Leistungsanforderung vorgeben.

Bei Vorlauftemperaturregelung arbeiten zwei verschachtelte Regelkreise:

1. Der CR100 berechnet aus der Raumtemperaturabweichung eine Vorlaufanforderung.
2. Die Gastherme regelt selbst die Brennerleistung, um den Vorlaufsollwert unter Berücksichtigung ihrer Betriebsgrenzen zu erreichen.

Der CR100 besitzt laut Herstellerdokumentation ein konfigurierbares PID-Verhalten. Die genaue Implementierung und die Koeffizienten sind nicht bekannt.

Laut bisheriger Auswertung der Bosch-Dokumentation kann ein Wärmeerzeuger bei mehreren CR100 bzw. Heizkreisen die höchste Sollwertanforderung verwenden. Das unterstützt konzeptionell unsere Maximumsstrategie. Es ist allerdings nicht gleichbedeutend mit einem dokumentierten Mehrraumregelungsmodus für mehrere Regler am selben hydraulischen Heizkreis. Insbesondere ist nicht daraus abzuleiten, dass ein CR100 und ein direkt schreibendes EMS-ESP konfliktfrei parallel betrieben werden können.

### 3.1 Warmwasserpriorität

Bei einer typischen Kombitherme erkennt die Gastherme die Warmwasserentnahme selbst, schaltet gegebenenfalls das Dreiwegeventil um und regelt die Brennerleistung anhand der Trinkwarmwassertemperatur. Sie muss dazu nicht die Zustimmung des Raumreglers einholen.

Über den EMS-Bus erhält der Raumregler Informationen zum Betriebszustand. Der CR100 besitzt zudem eine Einstellung für den Warmwasservorrang, wobei paralleler Betrieb eine geeignete Anlagenhydraulik voraussetzt.

**Offen:** Ob der konkrete CR100 während der Warmwasserbereitung seine Vorlaufanforderung zurückzieht, weiter sendet oder den Integralanteil einfriert, ist nicht geklärt. Die Gastherme muss jedenfalls ihre eigene Warmwasserpriorisierung und Schutzfunktionen behalten. Ein Mitschnitt des Busverkehrs vor, während und nach Warmwasserentnahme bzw. Komfortladung kann diese Frage für unsere Anlage beantworten.

## 4. Ursprünglicher Softwareentwurf (Referenzarchitektur)

### 4.1 Architektur

```text
Zone Wohnzimmer:  Sollwert + Istwert -> PI(D) -> T_VL,1 --+
Zone Arbeitszimmer: Sollwert + Istwert -> PI(D) -> T_VL,2 -+
Zone Schlafzimmer: Sollwert + Istwert -> PI(D) -> T_VL,3 --+-> MAX
Weitere Zonen:     Sollwert + Istwert -> PI(D) -> T_VL,n --+     |
                                                               v
                                            Begrenzung / Freigabe / Sicherheit
                                                               |
                                                               v
                                              MQTT -> EMS-ESP -> Gastherme
                                                               |
                                                interner Vorlaufregelkreis
                                                               |
                                                Heizkörper und Raumtemperatur
```

Die lokalen Heizkörperthermostate regeln weiterhin ihre Ventile. Die zentrale Software bestimmt die Vorlauftemperatur. Die Gastherme bestimmt intern die tatsächliche Brennerleistung und bedient weiterhin eigenständig Warmwasser und Schutzfunktionen.

### 4.2 Heizzonen statt einzelner Heizkörper

Eine Heizzone entspricht normalerweise einem Raum. Mehrere Heizkörper im selben Raum können einer Zone zugeordnet werden und denselben zentralen Raumregler verwenden. Ein eigener PID je Heizkörper ist nicht erforderlich, wenn die Heizkörper dieselbe Raumtemperatur regeln.

Pro Zone sollen langfristig konfigurierbar sein:

- Name und optional Home-Assistant-Bereich (Area).
- Ein oder mehrere Heizkörperthermostate (`climate`-Entitäten).
- Solltemperaturquelle (zunächst Sollwert der `climate`-Entität).
- Frei zuordenbarer Isttemperatursensor, einschließlich des internen Sensors eines Thermostats.
- Individuelle Reglerparameter (mindestens Kp und Ki; Kd optional).
- Optional Ventilstellung oder anderer Hinweis auf tatsächliche Wärmeabnahme, falls verfügbar.
- Aktivierung, Betriebsart und Verfügbarkeit.

Bei der Sensorauswahl über die UI sollten Sensoren aus demselben Home-Assistant-Bereich bevorzugt oder entsprechend eingeschränkt werden können. Eine technische Zuordnung zu anderen Bereichen sollte, sofern sinnvoll, weiterhin möglich sein.

### 4.3 Regelalgorithmus

Für Zone i:

```text
e_i(t) = T_soll,i(t) - T_ist,i(t)
u_i(t) = Kp_i * e_i(t) + Ki_i * Integral(e_i(t) dt)
T_VL,i(t) = F_i(u_i(t))
T_VL,soll(t) = max(T_VL,i(t) aller gültigen, anfordernden Zonen)
```

`F_i` steht für die Abbildung auf eine sinnvolle Vorlauftemperatur inklusive Begrenzungen. Der PI-Ausgang kann direkt in Temperatureinheiten parametrisiert werden; alternativ kann er einen normierten Wärmebedarf darstellen, der anschließend auf die Vorlauftemperatur abgebildet wird. Ein D-Anteil ist optional. Die genaue Abbildung, die Mindesttemperatur im aktiven Heizbetrieb und die Bedingung für `keine Heizanforderung` sind noch festzulegen.

Eine Vorlaufanforderung ist **keine physikalische Wärmeleistung**. Eine Summierung der Temperaturen wäre sinnlos; ein Mittelwert könnte den Raum mit dem größten Bedarf unterversorgen. Bei mehreren geöffneten Ventilen erhöht sich die Wärmeabnahme bei gleicher Vorlauftemperatur; die Gastherme reagiert darauf mit ihrem eigenen Leistungsregler.

Beispiel (rein illustrative Werte):

| Zone | Soll | Ist | Vorlaufanforderung |
|---|---:|---:|---:|
| Wohnzimmer | 18 °C | 19,2 °C | keine |
| Arbeitszimmer | 21 °C | 19,5 °C | 58 °C |
| Schlafzimmer | 18 °C | 17,8 °C | 32 °C |
| Badezimmer | 23 °C | 22,5 °C | 42 °C |
| Küche | 20 °C | 20,0 °C | 30 °C |
| **Zentral** | | | **58 °C** |

### 4.4 Regelungstechnische Risiken

**Zwei unabhängige Raumtemperaturregler:** FRITZ!DECT 301 regelt die Ventilöffnung; die zentrale Software regelt den Vorlauf. Beide beeinflussen dieselbe Raumtemperatur, kennen aber die Stellgröße des jeweils anderen Reglers nicht. Es können unnötig hohe Vorlaufanforderungen, Schwingungen und Takten entstehen. Unterschiedliche Temperaturmessorte können das verschärfen.

Eine alternative Strategie wäre, die Vorlauftemperatur so zu regeln, dass das am weitesten geöffnete Ventil ungefähr 90 % offen ist. Damit würde die Temperatur nur so hoch wie nötig gehalten. Diese Strategie ist mit den derzeit verfügbaren FRITZ!-Daten nicht direkt umsetzbar und wird zunächst nicht verfolgt.

**PI statt PID als einfacher Ausgangspunkt für eine Eigenentwicklung:** Raumtemperaturen ändern sich langsam, Sensoren melden diskret und unregelmäßig. Ein D-Anteil ist dadurch potenziell störanfällig. SAT besitzt bereits eine geglättete D-Berechnung, sodass dessen vorhandener PID zunächst unverändert getestet werden soll.

**Anti-Windup:** Integralbildung bei fehlender Wärmeabgabe oder Stellgrößenbegrenzung muss sinnvoll behandelt werden. Kritische Situationen sind Warmwasserbetrieb, Fensterlüftung, geschlossene Ventile, maximale Vorlauftemperatur, inaktive Zonen und fehlende Sensorwerte. Das Zurücksetzen oder Einfrieren des Integrals muss situationsabhängig erfolgen; nicht jeder dieser Fälle erfordert dieselbe Maßnahme. Ein Wechsel der führenden Zone sollte keine unnötigen Sprünge erzeugen.

**Takten und Hydraulik:** Ein einzelner kleiner Heizkörper kann weniger Wärme abnehmen als die minimale Brennerleistung. Alle Ventile können gleichzeitig schließen. Mindestvolumenstrom, Pumpennachlauf und thermische Schutzfunktionen sind deshalb zwingende Randbedingungen. Die Software ersetzt keine hydraulischen oder geräteinternen Sicherungen.

### 4.5 Ursprünglich vorgesehene Implementierungsform

Native Home-Assistant-Custom-Integration in Python, mit UI-Konfiguration statt einer umfangreichen Sammlung von Automatisierungen oder einem zusätzlichen externen Dienst. Bei einer Eigenentwicklung möglichst generische Kommunikation über konfigurierbare Home-Assistant-Entitäten, damit der Regler nicht zwingend an EMS-ESP oder bestimmte Heizkörperthermostate gebunden ist.

Zentrale Konfiguration: Ausgangsentität bzw. Schnittstelle für Vorlaufsollwert, Istvorlauf, optional Warmwasserstatus, zulässige Vorlaufgrenzen, Regelintervall, Ersatzbetrieb. Diagnoseentitäten: je Zone Soll/Ist, Regelabweichung, P/I/D-Anteile, Vorlaufanforderung, Gültigkeit; zentral angeforderter Vorlauf, führende Zone, Freigabe, Status und Fehler. Ein Regelintervall von beispielsweise 30–60 Sekunden ist ein Diskussionswert, keine endgültige Vorgabe.

## 5. SAT als vorhandene Implementierung

Repository: https://github.com/Alexwijn/SAT  
Lizenz: laut bisheriger Analyse GPL-3.0; vor einem Fork im Repository bestätigen und beachten.  
Bisheriger Untersuchungsstand: Tag `5.1.0` (laut bisheriger Recherche am 25.11.2026 veröffentlicht). Der Rooms-only-Modus wurde mit `5.0.0` eingeführt und ist noch sehr neu. Vor Installation die tatsächlich verfügbare Version und Kompatibilität prüfen.

SAT ist eine native Home-Assistant-Integration mit EMS-ESP-MQTT-Anbindung, raumbezogenen Reglern, Außentemperaturführung, Heizkurven und verschiedenen Optimierungs- und Diagnosefunktionen. Ein erster Test ist erheblich weniger aufwendig als eine Eigenentwicklung.

### 5.1 Vergleich mit den Anforderungen

| Anforderung | Vorläufiger Befund für SAT 5.1.0 |
|---|---|
| Native HA-Integration und UI-Konfiguration | Vorhanden. |
| Kein privilegierter Referenzraum | Rooms-only-Modus. |
| Beliebig viele Räume | Liste von `climate`-Entitäten; praktische Grenzen noch nicht untersucht. |
| Unabhängige Raumregler | Eigene PID- und Heizkurveninstanz je Raum. |
| Individuelle PID-Parameter je Zone | Nicht direkt über UI vorgesehen; gemeinsame Grundkonfiguration. |
| Reine Maximumsbildung | Nur bedingt; zusätzliche Begrenzungslogik. |
| Keine Ventilstellungsdaten erforderlich | Fallbacks vorhanden; Praxistest mit FRITZ!DECT 301 erforderlich. |
| Frei zuordenbare Temperatursensoren | Indirekt über `sensor_temperature_id` bzw. Better Thermostat; direkte UI-Zuordnung fehlt. |
| Ausschließlich Vorlaufsollwert schreiben | Nicht garantiert; SAT kann weitere Boilerparameter verändern. |
| Warmwasser bleibt Aufgabe der Therme | Grundsätzlich gegeben; Statusauswertung prüfen. |
| Betrieb ohne Außentemperatur | Nicht vorgesehen. |
| Ausfallsicherheit | Teilweise vorhanden; offene Systemausfälle und Kommunikationsüberwachung. |
| Mehrere Heizkörper je logischer Zone | Nicht als direkte Gruppenkonfiguration nachgewiesen. |
| Test ohne Boileransteuerung | Simulationsmodus vorhanden; Umfang vor Verwendung prüfen. |

### 5.2 PID und Heizkurve

Dateien: `custom_components/sat/pid.py`, `area.py`.

SAT kombiniert eine außentemperaturabhängige Vorsteuerung mit einem PID-Korrekturterm:

```text
T_VL,i = T_Heizkurve,i(T_aussen) + P_i + I_i + D_i
```

Die Heizkurve kann bereits auf eine Außentemperaturänderung reagieren, bevor eine Abweichung der Raumtemperatur entsteht (Feedforward).

Nach bisheriger Codeanalyse verwendet die automatische Parametrisierung für Heizkörperheizungen näherungsweise folgende Beziehungen:

```text
Kp = c * T_Heizkurve / 3
Ki = Kp / 8400 s
Kd = 588 s * Kp
```

`c` ist der Heizkurvenkoeffizient. Die genaue Gültigkeit und Bedeutung dieser Formeln im Code (Modus, Skalierung und Einheiten) vor Änderungen erneut prüfen. Es handelt sich zunächst um heuristische Parametrisierung, nicht um vollständige automatische Systemidentifikation eines Raumes. SAT besitzt darüber hinaus eine längerfristige Heizkurvenanalyse.

Weitere bisher ermittelte Eigenschaften:

- PID-Aktualisierung ungefähr alle 60 Sekunden.
- Integralbegrenzung abhängig von der Heizkurventemperatur; Integralbildung nur in einem begrenzten Bereich nahe dem Sollwert.
- Differentialanteil durch lineare Regression über vergangene Messwerte, adaptives Zeitfenster ungefähr 15–30 Minuten.
- Wiederherstellung gespeicherter PID-Zustände nach Neustart; manuelle Parametrisierung möglich.

**Entscheidung:** Bestehenden PID für den ersten Test übernehmen; keine eigene Regelungsoptimierung vor praktischen Daten.

### 5.3 Zusammenführung der Raumforderungen

Datei: `custom_components/sat/area.py`.

SAT verwendet laut bisheriger Analyse bei mindestens fünf anfordernden Räumen eine Begrenzung der höchsten Anforderung anhand des 75. Perzentils plus 5 K. Bei weniger als fünf anfordernden Räumen soll dieser Teil der Berechnung dem Maximum entsprechen. Zusätzlich können übertemperierte Räume den zentralen Vorlauf begrenzen; eine Schutzlogik berücksichtigt dabei kältere Räume.

Illustration: Bei Anforderungen von 32, 35, 36, 38, 40 und 65 °C könnte SAT je nach Perzentildefinition und weiteren Bedingungen den Vorlauf auf ungefähr 45 °C begrenzen, während unser reines Maximum 65 °C ergeben würde. Der konkrete Zahlenwert ist kein verifiziertes Testergebnis.

Zweck: Robustheit gegenüber Ausreißern und unnötig hohen Vorlauftemperaturen. Nachteil: Auch ein legitimer hoher Einzelraumbedarf kann begrenzt werden. Das widerspricht gegebenenfalls unserem Hauptziel.

**Entscheidung:** Zunächst akzeptieren und beobachten. Bei Bedarf eine konfigurierbare Strategie `Maximum` gegenüber der vorhandenen robusten Aggregation ergänzen.

### 5.4 FRITZ!DECT 301 ohne Ventilstellung

SAT unterscheidet nach bisheriger Analyse `requires_heat` und `is_calling`. Für die Wärmebedarfsbestimmung wird bei verfügbarer Ventilstellung unter anderem ein Schwellwert von 10 % verwendet; andernfalls wird auf den PID-Ausgang zurückgegriffen (Vergleich mit `COLD_SETPOINT`).

Für die Heizfreigabe werden vorhandene `hvac_action`-Informationen oder ein Vergleich von Soll- und Isttemperatur mit konfigurierbarem Offset herangezogen. Der zuvor identifizierte Offset-Bereich beträgt −1 bis +1 K. Die exakte Reihenfolge, die Vergleichsoperatoren und das Verhalten bei fehlenden oder widersprüchlichen Attributen sind vor Änderungen erneut zu prüfen.

Sind keine Zonen mehr anfordernd, kann SAT den Heizbetrieb beenden, auch wenn noch positive PID-Ausgänge vorhanden sind.

**Entscheidung:** FRITZ!-Thermostate zunächst unverändert als `climate`-Entitäten verwenden. Keine Ventilstellung voraussetzen. Besonders auf häufiges Ein-/Ausschalten nahe Solltemperatur und auf die Qualität der Heizfreigabe achten. Ein Offset ist erst nach Beobachtung anzupassen.

### 5.5 Externe Temperatursensoren

Datei: `custom_components/sat/area.py`, zuvor identifizierte Methode `Area.sensor_state()`.

Bisher ermittelte Auswahl:

1. Externer Sensor, wenn über das Attribut `sensor_temperature_id` der `climate`-Entität referenziert und verfügbar.
2. Interner Thermostatsensor als Fallback.
3. Raumtemperatur nicht verfügbar.

SAT überprüft dabei nach bisheriger Analyse auch die Aktualität von Daten. Eine direkte Sensorzuordnung pro Raum in seiner Konfiguration wurde nicht gefunden.

**Erster Test:** interne FRITZ!-Temperaturwerte nutzen. Keine zusätzliche Integration als Voraussetzung einführen.

**Zwischenlösung:** Better Thermostat kann einen externen Sensor mit einem physischen Heizkörperthermostat in einer virtuellen `climate`-Entität kombinieren. SAT berücksichtigt bestimmte Better-Thermostat-Attribute. Zu beachten: Better Thermostat kann selbst Sollwerte des FRITZ!-Thermostats verändern und damit die lokale Regelung beeinflussen; Eignung separat testen.

**Bevorzugte spätere Erweiterung:** direkte Zuordnung eines Temperatursensors je SAT-Raum, einschließlich definierter Fallbacks und bereichsbezogener Auswahl. Mögliche Ansatzpunkte: `config_flow.py`, `entry_data.py`, `area.py`, `translations/*.json`, `tests/`. Dateinamen und Schnittstellen vor Implementierung abgleichen.

### 5.6 EMS-ESP und MQTT-Kommunikation

Dateien: `custom_components/sat/coordinator/mqtt/ems.py` und `coordinator/mqtt/__init__.py`.

SAT verwendet MQTT direkt und nicht einfach die bereits durch MQTT Discovery erzeugten HA-Entitäten. Die folgenden Topics beziehen sich auf den standardmäßigen MQTT-Basispfad `ems-esp`; unsere tatsächliche Konfiguration ist abzugleichen.

**Eingehende Boilerdaten:** `ems-esp/boiler_data`. Laut bisheriger Analyse benötigt SAT das EMS-ESP-Format `Nested`, um die Warmwasserdaten im selben Topic zu erhalten. Ein Wechsel des Datenformats darf bestehende HA-Entitäten oder Automatisierungen nicht unbeabsichtigt beeinträchtigen.

| Datenfeld | Bedeutung |
|---|---|
| `selflowtemp` | Vorlaufsolltemperatur |
| `curflowtemp` | Vorlaufisttemperatur |
| `rettemp` | Rücklauftemperatur |
| `burngas` | Brennerstatus |
| `curburnpow` | Aktuelle Brennerleistung |
| `burnminpower` | Minimale Brennerleistung |
| `burnmaxpower` | Maximale Brennerleistung |
| `heatingactive` | Heizbetrieb aktiv |
| `tapwateractive` | Warmwasserbetrieb aktiv |
| `dhw/charging` | Warmwasserladung aktiv (logischer Pfad; tatsächliches JSON prüfen) |

**Ausgehende Befehle:** `ems-esp/boiler`. Beispiel des bisher identifizierten Formats:

```json
{"cmd": "selflowtemp", "value": 45}
```

Beendigung der Heizanforderung laut bisheriger Analyse:

```json
{"cmd": "selflowtemp", "value": 0}
```

Die Beispiele sind zur Dokumentation des Schnittstellenkonzepts gedacht, nicht als Aufforderung, die Befehle vor dem Test unkontrolliert auszuführen. Die konkrete Bedeutung von `0`, die akzeptierten Werte und das Wiederholungsintervall sind am Gerät zu verifizieren. Der zentrale SAT-Regelzyklus wurde mit fünf Sekunden angegeben; das ist nicht zwingend identisch mit dem Intervall tatsächlich gesendeter MQTT-Befehle.

SAT kann neben der Vorlauftemperatur weitere Boilerparameter schreiben:

| Schreibbefehl | Funktion |
|---|---|
| `selflowtemp` | Vorlaufsolltemperatur |
| `burnmaxpower` | Maximale Brennerleistung |
| `heatingtemp` | Maximale Heiztemperatur |
| `dhw/seltemp` | Warmwassersolltemperatur |
| `dhw/tapactivated` | Warmwasserfunktion |

Insbesondere `burnmaxpower` soll auch in der regulären Heizungssteuerung geschrieben werden. Ob und unter welchen Bedingungen jeder dieser Befehle tatsächlich ausgeführt wird, ist vor einem aktiven Test zu überprüfen. Die bisherige Anlagenkonfiguration ist zu sichern bzw. zu dokumentieren. Keine unnötigen Änderungen an Warmwasser- oder Leistungsgrenzen vornehmen.

**Langfristiges Ziel:** optionaler Betriebsmodus, der ausschließlich Vorlaufsollwert und gegebenenfalls eine unbedingt erforderliche Heizfreigabe schreibt. Geräteinterne Brennermodulation, Warmwasser und Schutzfunktionen bleiben unangetastet.

### 5.7 Koexistenz mit dem CR100

Ein aktiver CR100 kann direkt geschriebene Vorlaufsollwerte von EMS-ESP wieder überschreiben. Die bisherige Recherche in der EMS-ESP-Dokumentation und einem zugehörigen Issue spricht gegen den parallelen aktiven Betrieb beider Sollwertgeber im selben Heizkreis.

- Im Simulationsbetrieb bleibt der CR100 der einzige aktive Regler.
- Für einen späteren aktiven Test muss geklärt werden, wie der CR100 bestimmungsgemäß deaktiviert bzw. außer Betrieb genommen und wieder aktiviert werden kann.
- Eine konfliktfreie Übernahme und Rückgabe der Regelung ist nicht Bestandteil der bisher identifizierten SAT-Funktionen.
- Keine eigenmächtige Änderung an der Gastherme, elektrischen Anschlüssen oder sicherheitsrelevanten Einstellungen; erforderliche Maßnahmen und Zulässigkeit anhand des konkreten Modells und ggf. mit einem Fachbetrieb klären.

### 5.8 Warmwasserbetrieb

Dateien: `heating_control.py`, EMS-MQTT-Adapter; weitere betroffene Regelungsmodule prüfen.

Vorläufiger Codebefund:

- SAT unterscheidet Heiz- und Warmwasserbetrieb anhand von `tapwateractive` und `dhw/charging`.
- Bestimmte Optimierungsalgorithmen werden während der Warmwasserbereitung ausgesetzt. Erhöhte Vorlauftemperaturen sollen auch etwa fünf Minuten nach Ende des Warmwasserbetriebs nicht fälschlich als Überschwingen gewertet werden.
- Die Vorlaufanforderung wird nach bisheriger Analyse weiter berechnet und gesendet. Die eigentliche Warmwasserpriorisierung obliegt der Therme.
- Die Raum-PID-Integrale werden nicht ausdrücklich für die Dauer der Warmwasserbereitung eingefroren. Die eingeschränkte Integralbildung nahe dem Sollwert (in der bisherigen Analyse ±0,1 K) kann das Windup-Risiko reduzieren, beseitigt es aber nicht grundsätzlich.
- Ein möglicher Fallback auf `tapactivated` ist kritisch: Die aktivierte Warmwasserfunktion bedeutet nicht, dass gerade Warmwasser bereitet wird.

**Prüfziel:** Tatsächlichen Warmwasserstatus korrekt erkennen; keine Beeinträchtigung der Trinkwarmwasserbereitung; keine unbegründete Änderung der Warmwasserparameter oder des Heizverhaltens nach Ende der Warmwasserbereitung.

### 5.9 Ausfallsicherheit

Dateien: `demand_control.py`, `area.py`, MQTT-Adapter und Shutdown-Logik.

| Ausfallsituation | Vorläufiger Befund / offene Frage |
|---|---|
| Externer Raumtemperatursensor fällt aus | Interner Thermostatsensor als Fallback vorgesehen. |
| Einzelner Raum fällt vollständig aus | Möglicherweise bleibt sein letzter PID-Ausgang wirksam; gezielt prüfen. |
| Alle Raumtemperaturen fehlen | Abschaltversuch nach etwa zehn Minuten laut bisheriger Analyse. |
| Außentemperatur fehlt | Abschaltversuch nach etwa zehn Minuten; mehrere Quellen möglich. |
| HA wird regulär beendet | Abschaltbefehl vorgesehen; Zustellung prüfen. |
| Raspberry Pi verliert plötzlich Strom | Kein Abschaltbefehl durch HA möglich. |
| MQTT-Verbindung bricht ab | Abschaltbefehl möglicherweise nicht zustellbar. |
| EMS-ESP empfängt keine aktuellen Boilerdaten | Eigener kontinuierlicher Timeout im SAT-EMS-Adapter bisher nicht gefunden. |
| EMS-ESP fällt aus | Verhalten der Therme ohne Sollwerttelegramme unbekannt. |
| CR100 als Ersatzregler | Automatische Rückgabe der Kontrolle nicht implementiert bzw. nicht nachgewiesen. |

EMS-Geräte können sich bei ausbleibenden Sollwertvorgaben unterschiedlich verhalten. Einige fallen nach ungefähr einer Minute auf eine lokale Einstellung zurück; andere können die letzte Anforderung länger beibehalten. Ein solcher Timeout ist für unsere Anlage nicht nachgewiesen. Zu prüfen ist auch, ob das EMS-ESP-Gateway seinerseits zuletzt empfangene Anforderungen wiederholt.

**Anforderungen an einen sicheren späteren Regelbetrieb:**

- Veraltete Eingänge und Kommunikationsverluste erkennen; ausgefallene Zonen aus der Anforderungsberechnung entfernen oder bewusst in einen dokumentierten Fallback überführen.
- Keine unbegrenzte Wiederholung veralteter Sollwerte.
- Definiertes und getestetes Verhalten bei Verlust von HA, MQTT oder EMS-ESP; ein Watchdog in HA allein genügt bei einem Stromausfall von HA nicht.
- Gegebenenfalls ein unabhängiger Watchdog am Gateway bzw. ein geräteinterner Timeout oder ein anderer geeigneter Ersatzbetrieb. Die technische Realisierbarkeit ist offen.
- Frostschutz, Mindestvolumenstrom und herstellereigene Schutzfunktionen erhalten. Weder `Heizung aus` noch ein fester Ersatzvorlauf ist ohne Kenntnis der Anlage pauschal als sichere Lösung anzunehmen.
- Manueller Rückweg zur ursprünglichen Regelung muss dokumentiert und verfügbar sein.

### 5.10 Außentemperatur

Datei: `outside_temperature.py`.

SAT benötigt nach bisheriger Analyse eine Außentemperatur. Mehrere Quellen können konfiguriert werden; ein lokaler Sensor wird gegenüber einer Wetterintegration bevorzugt. Der ursprüngliche Entwurf sah zunächst eine reine Raumtemperaturregelung ohne diese zusätzliche Datenabhängigkeit vor.

**Erster Test:** vorhandene geeignete lokale Messung oder HA-Wetterintegration verwenden. Bei Bedarf später die Abhängigkeit vom Außenwert reduzieren bzw. einen optionalen rein raumtemperaturgeführten Modus ergänzen.

## 6. Geplanter erster Versuch

### Phase A – Vorbereitung und Simulationsbetrieb (nächster Schritt)

1. Aktuelle SAT-Version und Kompatibilität mit vorhandener Home-Assistant- und EMS-ESP-Version prüfen. Den verwendeten Release-Tag festhalten.
2. Home-Assistant-Konfiguration und aktuelle Einstellungen von Gastherme, CR100 und EMS-ESP dokumentieren bzw. sichern.
3. SAT installieren; Einrichtung anhand der zur Version passenden Dokumentation.
4. **Vor dem ersten aktiven Regelbetrieb** den Simulationsmodus konfigurieren und verifizieren, dass keine Boiler-Schreibbefehle gesendet werden. Separat sicherstellen, dass SAT keine Sollwerte der FRITZ!-Thermostate verändert. Simulation im MQTT-Adapter bedeutet nicht automatisch, dass alle anderen HA-Service-Aufrufe unterdrückt werden. Falls die Einrichtung bereits vorher schreibend zugreift, zuerst eine isolierte Testkonfiguration bzw. einen geeigneten Schutz gegen Schreibzugriffe verwenden.
5. CR100 während der Simulation unverändert als aktiven Regler belassen.
6. Berechnungen und tatsächliches Anlagenverhalten über einen aussagekräftigen Zeitraum vergleichen, inklusive Sollwertänderungen und Warmwasserentnahme.

**Vorgesehene Startkonfiguration (UI-Bezeichnungen können je nach Version abweichen):**

| Einstellung | Auswahl |
|---|---|
| SAT-Version | Zunächst `5.1.0`, sofern verfügbar und kompatibel; bewusst gewählte Version dokumentieren. |
| Gateway | EMS-ESP MQTT |
| Modus | Rooms-only |
| Zentraler Raumtemperatursensor | Keiner |
| Räume | Alle relevanten FRITZ!DECT 301 als `climate`-Entitäten |
| `main_climates` | Keine |
| Physischer Thermostat innerhalb SAT | Keiner; CR100 bleibt außerhalb SAT aktiv. |
| Temperaturmessung | Zunächst FRITZ!-interne Sensoren |
| Außentemperatur | Geeignete vorhandene Quelle |
| PID | Automatische Parametrisierung |
| Simulationsmodus | Aktiviert und überprüft |
| Sollwertsynchronisierung / Thermostatsteuerung | Keine unbeabsichtigte Synchronisierung bzw. Änderung der Raumthermostate |

### Phase B – Auswertung und Funktionsprüfung

Möglichst folgende Größen zeitlich gemeinsam aufzeichnen (verfügbare Entitäten und Logs nach Installation erfassen):

- Pro Raum: Solltemperatur, Isttemperatur, Zeitpunkt der letzten gültigen Messung, HVAC-Zustand, berechneter Bedarf/Vorlauf, P/I/D-Anteile soweit verfügbar.
- Zentral: SAT-Vorlaufanforderung vor und nach Begrenzungen, führende Zone, Heizfreigabe, Außentemperatur, gegebenenfalls Heizkurventemperatur.
- Therme: tatsächlicher Vorlaufsollwert und -istwert, Rücklauftemperatur, Brennerstatus und -leistung, Pumpenstatus soweit verfügbar, Warmwasserstatus.
- CR100: Vorlaufanforderung, sofern separat auslesbar.
- Kommunikationsstatus und relevante Warnungen; bei Bedarf EMS-Bus-Mitschnitt und MQTT-Logs.

| Szenario | Erwartung / Prüfziel |
|---|---|
| Wohnzimmer warm oder abgesenkt, Arbeitszimmer kalt | SAT fordert trotzdem einen ausreichend hohen Vorlauf an. |
| Nur ein Raum erhöht seinen Sollwert | Bedarf der anderen Räume unterdrückt diesen nicht unbegründet. |
| Mehrere Räume fordern gleichzeitig an | Aggregation ist nachvollziehbar; Begrenzungen werden sichtbar. |
| Alle Räume erreichen ihren Sollwert | Bedarf fällt auf ein sinnvolles Niveau bzw. endet bei fehlender Wärmeabnahme. |
| Ein Raum liegt knapp unter dem Sollwert | Heizfreigabe und Offset verursachen kein unnötiges Flattern. |
| Warmwasserentnahme bzw. Komfortladung | SAT erkennt den Betriebszustand korrekt und interpretiert den warmwasserbedingten Vorlauf nicht als Heizüberschwingen. |
| Sensor bzw. Datenquelle nicht verfügbar | Fallback, Ausschluss oder Fehlerzustand entspricht der beabsichtigten Logik. |
| Neustart von HA / SAT | Reglerzustände und Verfügbarkeit werden nachvollziehbar wiederhergestellt. |
| Simulation aktiv | Keine ausgehenden Boiler-Schreibbefehle und keine ungewollte Änderung der FRITZ!-Sollwerte. |

**Grenze der Simulation:** Der reale Vorlauf wird weiterhin vom CR100 bestimmt. SAT befindet sich damit nicht in einem geschlossenen Regelkreis mit eigener Stellgröße. PID-Integrale, Anpassungsalgorithmen und berechnete Temperaturen können sich anders entwickeln als im späteren aktiven Betrieb. Simulation prüft vor allem Datenerfassung, Bedarfsberechnung, Plausibilität und Kommunikation – nicht abschließend Regelgüte oder Energieverbrauch.

### Phase C – Beaufsichtigter aktiver Versuch (erst nach Phase A/B)

Voraussetzungen:

- Genaues Thermenmodell sowie zulässige Betriebsart ohne CR100 geklärt.
- Sichere Hydraulik bei geschlossenen Heizkörperventilen geklärt.
- Schreibbefehle und deren Auswirkungen bekannt, insbesondere Vorlauf, Heizleistungsbegrenzung und Warmwasserparameter.
- Definierter manueller Rückweg zur ursprünglichen Anlage vorhanden.
- Verhalten bei Kommunikationsausfall und ausbleibenden Sollwerttelegrammen geklärt, insbesondere beim Übergang in einen unbeaufsichtigten Betrieb.

Erst dann SAT als einzigen aktiven Sollwertgeber testen. Warmwasserfunktion, Vorlauftemperatur, Raumtemperaturen, Brennertakten, Heizfreigabe und Rückkehr zur ursprünglichen Regelung beobachten. Fehlerfälle nicht unkontrolliert im laufenden Heizbetrieb provozieren; ein sicherer Testablauf ist vorher festzulegen.

Es sind noch keine festen Kp-/Ki-/Kd-Werte, Vorlaufgrenzen, Heizkurvenkoeffizienten oder Schwellwerte beschlossen. Die Werte aus früheren Beispielen (z. B. 30–65 °C Vorlauf) sind lediglich Illustrationen und dürfen nicht ungeprüft als Anlageneinstellungen übernommen werden.

## 7. Backlog für einen möglichen SAT-Fork

Die Prioritäten betreffen die angestrebte Weiterentwicklung, nicht die Voraussetzung, sämtliche Funktionen vor dem ersten Versuch zu implementieren. Sicherheitsrelevante offene Punkte haben unabhängig davon Vorrang vor unbeaufsichtigtem aktivem Betrieb.

| ID | Erweiterung | Priorität | Ziel / Motivation |
|---|---|---|---|
| SAT-01 | Direkte externe Temperatursensorzuordnung je Zone | Hoch | Keine zusätzliche Integration nur zur Sensorzuordnung erforderlich; bewusster Fallback. |
| SAT-02 | Ausgefallene Raumdaten korrekt behandeln | Hoch | Kein unbegrenzter Einfluss eines veralteten PID-Ausgangs. |
| SAT-03 | Kontinuierliche Überwachung der EMS-/MQTT-Datenaktualität | Hoch | Datenverlust erkennen und definiert darauf reagieren. |
| SAT-04 | Definierter Ersatzbetrieb / Watchdog | Hoch | Verhalten auch bei hartem Ausfall von HA oder MQTT absichern; ggf. Änderung außerhalb SAT nötig. |
| SAT-05 | Minimaler Schreibmodus (Vorlauftemperatur) | Mittel | Keine unnötige Änderung von Leistung, Heizgrenzen oder Warmwasserparametern. |
| SAT-06 | Reine Maximumsbildung als wählbare Strategie | Mittel | Auch hoher legitimer Einzelraumbedarf bleibt maßgeblich. |
| SAT-07 | Individuelle PID-Koeffizienten pro Zone | Mittel | Unterschiedliche thermische Eigenschaften einzelner Räume berücksichtigen. |
| SAT-08 | Explizite Behandlung der Warmwasserunterbrechung im Raumregler | Nach Test | Korrekte Statusauswertung, ggf. Anti-Windup während fehlender Stellwirkung. |
| SAT-09 | Optionaler Betrieb ohne Außentemperatur | Optional | Weniger Datenabhängigkeiten, rein raumtemperaturbasierter PI(D)-Modus. |
| SAT-10 | Mehrere Heizkörperthermostate einer Zone zuordnen | Optional | Logische Räume statt ein Regler je Heizkörper. |
| SAT-11 | Bereichsbezogene Sensorauswahl in der UI | Optional | Übersichtliche Konfiguration mittels HA Area/Entity/Device Registry. |
| SAT-12 | Generischer HA-Entitätsadapter | Optional | Vorlaufregelung auch für andere Gateways und Heizsysteme einsetzbar machen. |

Für einen Fork erst den konkreten Ausgangs-Commit festhalten. Kleine, nachvollziehbare Änderungen bevorzugen; für sicherheitsrelevante Logik und geänderte Reglerpfade Tests ergänzen. Vorab vorhandene Testsuite prüfen. Sinnvolle allgemeine Verbesserungen können gegebenenfalls upstream vorgeschlagen werden. Keine vollständige Neuarchitektur ohne konkreten Bedarf.

## 8. Entscheidungen und offene Punkte im Überblick

### Festgehaltene Entscheidungen

- Erst SAT ausprobieren, dann anhand praktischer Erkenntnisse entscheiden, ob Fork, Upstream-Erweiterung oder Eigenentwicklung sinnvoll ist.
- Ursprünglichen Entwurf als langfristige Referenz behalten.
- Kein zentraler Referenzraum; eigenständige Raum-Sollwerte.
- Keine Ventilstellungsdaten als Voraussetzung (FRITZ!DECT 301 liefert diese derzeit nicht an HA).
- Erster Versuch mit internen Thermostatsensoren, vorhandenen SAT-PID-Reglern und Simulationsmodus.
- Keine unnötigen Zusatzintegrationen oder komplizierten Erweiterungen vor dem ersten Test.
- Langfristig frei zuordenbare Isttemperatursensoren und möglichst reine, begrenzte Vorlaufvorgabe.
- Gastherme behält ihre internen Regel- und Schutzfunktionen sowie Warmwasserpriorisierung.

### Offene technische Fragen

- Welches konkrete Gasthermenmodell ist installiert und welche EMS-Variante nutzt es?
- Wie verhält sich die Therme bei direkt geschriebener Vorlaufanforderung ohne CR100, insbesondere bei `0` und bei ausbleibenden Telegrammen?
- Wie lässt sich der CR100 für einen aktiven Versuch bestimmungsgemäß deaktivieren und später wieder als Regler verwenden?
- Welche Boilerbefehle sendet die tatsächlich installierte SAT-Version bei Setup, Normalbetrieb, Warmwasser, Fehler und Shutdown?
- Welche Daten und HA-Entitäten liefern die FRITZ!-Thermostate tatsächlich, insbesondere `hvac_action`, Zeitstempel und interne Temperatur?
- Welche Daten liefert EMS-ESP zur Warmwasseraktivität und wie zuverlässig werden diese von SAT erkannt?
- Ist die hydraulische Mindestversorgung bei sämtlichen geschlossenen Heizkörperventilen gewährleistet?
- Wie ausgeprägt sind Takten, Überschwingen, konkurrierende Regler und Einzelraumbedarfsbegrenzung in der Praxis?
- Welche SAT-Erweiterungen sind nach dem Versuch wirklich erforderlich?

## 9. Quellen und Einstiegspunkte für weitere Arbeit

Die Links wurden in den bisherigen Gesprächen als Quellen bzw. Einstiegspunkte verwendet. Sie wurden für dieses Dokument nicht nochmals abgerufen; insbesondere Quellcodepfade, Tag und Funktionsbeschreibungen vor Weiterentwicklung überprüfen.

### Bosch/Junkers und EMS

- Bosch CR100/CW100 – Installationsanleitung für den Fachmann: https://junkers-de-de.boschhc-documents.com/download/pdf/file/6720809984.pdf
- EMS-ESP Special Functions (direkte Vorlaufsollwertvorgabe, Betrieb ohne Thermostat): https://docs.emsesp.org/Special-Functions
- EMS-Bus-Dokumentation: https://docs.emsesp.org/de/EMS-bus
- EMS-ESP Issue #2330 (möglicher Konflikt mit physischem Regler): https://github.com/emsesp/EMS-ESP32/issues/2330

### SAT

- Repository: https://github.com/Alexwijn/SAT
- Releases: https://github.com/Alexwijn/SAT/releases
- Version 5.1.0: https://github.com/Alexwijn/SAT/tree/5.1.0
- `pid.py`: https://github.com/Alexwijn/SAT/blob/5.1.0/custom_components/sat/pid.py
- `area.py`: https://github.com/Alexwijn/SAT/blob/5.1.0/custom_components/sat/area.py
- `coordinator/mqtt/ems.py`: https://github.com/Alexwijn/SAT/blob/5.1.0/custom_components/sat/coordinator/mqtt/ems.py
- `coordinator/mqtt/__init__.py`: https://github.com/Alexwijn/SAT/blob/5.1.0/custom_components/sat/coordinator/mqtt/__init__.py
- `heating_control.py`: https://github.com/Alexwijn/SAT/blob/5.1.0/custom_components/sat/heating_control.py
- `demand_control.py`: https://github.com/Alexwijn/SAT/blob/5.1.0/custom_components/sat/demand_control.py
- `outside_temperature.py`: https://github.com/Alexwijn/SAT/blob/5.1.0/custom_components/sat/outside_temperature.py

### Verwandte Projekte und Home Assistant

- Better Thermostat, Gerätekompatibilität: https://better-thermostat.org/working-devices/compatibility/
- Versatile Thermostat (alternative virtuelle Thermostate und zentrale Heizungsanforderung): https://www.versatile-thermostat.org/en/docs/feature-central-boiler/
- Active Heating Manager (alternative ventilstellungsbasierte Vorlaufregelung): https://community.home-assistant.io/t/active-heating-manager-add-on-smart-trv-based-boiler-control/955093
- HA-Selektoren für die Konfigurationsoberfläche: https://www.home-assistant.io/docs/blueprint/selectors

## 10. Projektfortschritt und Pflege dieses Dokuments

| Datum | Stand |
|---|---|
| 28.11.2026 | Funktionsweise CR100, EMS und Warmwasservorrang diskutiert. Mehrzonen-Vorlaufregelung konzipiert. SAT als Alternative untersucht. Entscheidung: zunächst Simulation und Erprobung, anschließend gezielte Erweiterungen nach Bedarf. |
| 28.11.2026 | Diese Markdown-Dokumentation als langfristiger Kontext erstellt. Keine SAT-Installation oder aktiver Heizungsversuch durchgeführt. |

Bei weiterer Arbeit insbesondere reale Konfiguration, verwendete Softwareversionen, Messergebnisse, bestätigte bzw. widerlegte Annahmen, aufgetretene Probleme und Entscheidungen ergänzen. Den ursprünglichen Entwurf und bereits dokumentierte Entscheidungen nicht stillschweigend durch den jeweils aktuellen Implementierungsstand ersetzen.

**Historischer Wiedereinstieg (28.11.2026; inzwischen überholt, siehe [project-status.md](project-status.md)):** Dieses Dokument als Projektkontext heranziehen. Nächste Aufgabe ist Phase A: SAT passend zur vorhandenen Umgebung installieren und den schreibfreien Simulationsbetrieb mit allen relevanten FRITZ!DECT-301-Thermostaten einrichten. Die bisherige CR100-Regelung bleibt dabei aktiv. Erst danach die tatsächlichen Ergebnisse auswerten und die nächsten Schritte festlegen.

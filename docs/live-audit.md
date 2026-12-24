# Was sagt die KI, was steht in der Studie?

Vier Aussagen aus zwei echten Webrecherchen lassen sich direkt mit den
Originalarbeiten vergleichen. Aufschlussreich ist schon die erste Zahl.
**55,8 % weniger Zeit** und **55,8 % schneller** klingen ähnlich. Nur die
erste Formulierung benennt eindeutig die gemessene Größe.

Die grauen Zitatblöcke geben Ausschnitte aus den deutschsprachigen
Modellantworten wieder. Die Einordnung darunter entstand beim anschließenden
Abgleich mit den Fachartikeln. Für beide Läufe plante und schrieb
DeepSeek V4.1 Flash 1214. DeepSeek V4 Flash 0731 prüfte separat einzelne
Quellenauszüge. Die damaligen Protokolle enthalten nur Summen. Deshalb
ordne ich keiner der vier Aussagen nachträglich ein Modellurteil zu.

## 1. Was verkürzt sich um 55,8 %?

[Programmieren mit KI](../frontend/lib/example-trace.json) · 23. Dezember 2026 · Graph v6 · Aussage 1

> In Peng et al.s kontrolliertem Experiment bearbeiteten Entwickler eine HTTP-Server-Aufgabe in JavaScript mit GitHub-Copilot-Zugang 55,8 % schneller als die Kontrollgruppe.

Der Bericht verwies auf BibBase. Im [Original von Peng et al., Seite 5](https://arxiv.org/pdf/2302.06590#page=5)
stehen die Mittelwerte der Personen, die die Aufgabe erfolgreich abschlossen.
Mit Copilot betrug die Bearbeitungszeit 71,17 Minuten, in der Kontrollgruppe
160,89 Minuten. Die Reduktion lässt sich nachrechnen.

```text
(160,89 − 71,17) / 160,89 = 0,5576 ≈ 55,8 %
```

**Präziser formuliert** brauchten die erfolgreichen Teilnehmenden mit
Copilot für diese einzelne Aufgabe im Mittel 55,8 % weniger Zeit.
Die Erfolgsquote ist eine eigene Messgröße. Wer alle Teilnehmenden
einbezieht, stellt eine andere Frage.

## 2. Warum zeigt eine andere Studie mehr Zeitaufwand?

Gleicher Lauf · Aussage 2

> In METRs randomisierter kontrollierter Studie erhöhte die Erlaubnis früher KI-Tools die Bearbeitungszeit um 19 % über 246 Aufgaben von 16 erfahrenen Open-Source-Entwicklern in ausgereiften Projekten.

Die Zahlen und die Richtung stimmen mit der [METR-Studie, Seite 2](https://arxiv.org/pdf/2507.09089#page=2)
überein. „Früh“ bezieht sich auf die verfügbaren Werkzeuge Anfang 2025.
Die Entwickler kannten die Repositories bereits. Für jede Aufgabe wurde
ausgelost, ob KI erlaubt war. Hier zählt die Erlaubnis unabhängig davon,
wie intensiv jemand die Werkzeuge tatsächlich nutzte.

**Für ein Team** lohnt sich eine getrennte Messung an neuen Aufgaben
und an Änderungen im vertrauten Projekt. Ein Mittelwert aus diesen beiden
Experimenten ließe die Unterschiede in Aufgaben und Vergleichsgruppen
verschwinden.

## 3. Stimmen die Bezugsgrößen beim hybriden Arbeiten?

[Hybrides Arbeiten](../frontend/lib/hybrid-trace.json) · 24. Dezember 2026 · Graph v8 · Aussage 2

> Im sechsmonatigen Experiment lag die Kündigungsquote in der Kontrollgruppe bei 7,20% und in der Hybridgruppe bei 4,80%, eine absolute Differenz von 2,4 Prozentpunkten bzw. eine relative Reduktion um ein Drittel (33%; P=0,043).

Diese Rechnung stimmt mit [Bloom, Han und Liang, Abbildung 2](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/#Fig2)
überein. Von 7,2 % auf 4,8 % sind es 2,4 Prozentpunkte. Teilt man 2,4
durch den Ausgangswert 7,2, erhält man ein Drittel.

Die Beschreibung der Gruppen an anderer Stelle im Bericht lässt einen
wichtigen Punkt aus. Das [Studiendesign](https://www.nature.com/articles/s41586-024-07500-2.pdf#page=1)
gab der Hybridgruppe die **Möglichkeit**, mittwochs und freitags zu Hause
zu arbeiten. Die Zuteilung sagt noch nichts über die tatsächlich zu Hause
verbrachten Tage aus. Die 1.612 Beschäftigten arbeiteten in zwei Sparten
desselben Unternehmens.

## 4. Sind zwei Veröffentlichungen auch zwei Experimente?

Gleicher Lauf · Aussage 5

> Ein früheres NBER-Arbeitspapier derselben Autoren berichtete einen Anstieg der geschriebenen Codezeilen um 8% in der Hybridgruppe.

Das [Arbeitspapier, Seite 5](https://www.nber.org/system/files/working_papers/w30292/revisions/w30292.rev0.pdf#page=5)
berichtet diesen Unterschied für die IT-Ingenieurinnen und -Ingenieure.
Die [Zeitschriftenfassung](https://pmc.ncbi.nlm.nih.gov/articles/PMC11208135/)
berichtet beim Äquivalenztest für Codezeilen keinen praktisch bedeutsamen
Unterschied. Beide Veröffentlichungen behandeln dasselbe Experiment.
In einer Evidenzmatrix gehören sie deshalb zu derselben Studie. Die Zahl
der Codezeilen und die Leistungsbewertungen gehören in getrennte Zeilen.

## Was sich am System geändert hat

| Beobachtung | Änderung im Produkt | Verbleibende Grenze |
| --- | --- | --- |
| Ein Beleg kann eine mehrdeutige Zahl wiederholen. | [Prüfregeln für Messgrößen](../backend/src/abundance_research/application/measurements.py) vergleichen unter anderem Zeit und Geschwindigkeit sowie Prozent und Prozentpunkte. [Tests](../backend/tests/test_measurements.py) decken Deutsch und Englisch ab. | Eine Sekundärquelle kann denselben Fehler enthalten wie der Bericht. |
| Zwei URLs können zur selben Arbeit führen. | Der [Berichtsvertrag](../backend/src/abundance_research/application/report_contract.py) erkennt ausgewählte DOI- und Versionsvarianten. | Verschiedene Publikationen desselben Experiments brauchen weiterhin eine fachliche Einordnung. |
| Der erste Lauf prüfte vier von vier Aussagen, der zweite zwei von fünf. | Seit Graph v11 zeigt das private [Rechercheprotokoll](orchestration.md#inspect-individual-citations) jede geprüfte Zuordnung und offene Prüfungen separat. | Die genaue Ursache der drei fehlenden Urteile im zweiten Lauf bleibt unbekannt. |

Beide Berichte verwendeten jeweils zwei von neun aufgenommenen Quellen.
Damit verfehlten sie den festgelegten Mindestanteil von 25 %. Weitere Kopien
derselben Studie würden die Zahl leicht erhöhen, aber keine unabhängige
Bestätigung liefern. Die vier ausgewählten Aussagen erlauben keine Schätzung
der allgemeinen Fehlerquote.

[Alle Messläufe und Kosten](live.md) · [Produktvorführung](produktvision.md) · [Zurück zum Projekt](../README.md)

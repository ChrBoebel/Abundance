# Abundance · Wissenschaftliche Literatur finden und einordnen

Eine Doktorandin möchte wissen, wie sich große Sprachmodelle auf Beschäftigung auswirken. Sie kennt die englischen Fachbegriffe noch nicht. Sie braucht einen Einstieg, eine Möglichkeit, Referenzen weiterzuverfolgen, und Platz für eigene Urteile über Studiendesign und Ergebnisse.

Abundance führt von einer deutsch formulierten Frage zu Originalarbeiten, einer persönlichen Bibliothek und einer vergleichbaren Übersicht der Befunde. Die [Gestaltung](design.md) orientiert sich an wissenschaftlichen Publikationen und modernen Suchwerkzeugen. Beim Tippen entwirrt sich der rote Faden. In der Trefferliste zeigt er echte Zitationen und führt zum ausgewählten Werk.

## Kurze Produktvorführung

1. **Eine Forschungsfrage stellen.** Bei aktiviertem lokalem E5 „Welche Auswirkungen könnten große Sprachmodelle auf den Arbeitsmarkt haben?“ eingeben. Ohne das Modell zeigt „Suchvergleich“ unten auf der Seite den gespeicherten Vergleich derselben Frage, Nummer 11. Die Treffer enthalten englischsprachige Arbeiten.
2. **Die Herkunft verfolgen.** „Deep Learning“ wählen oder den Nature-Artikel direkt über die DOI `10.1038/nature14539` suchen. Den Artikel öffnen und einer Verbindung unter „Zitiert“ oder „Zitiert von“ folgen. Die Zahl der lokalen Verknüpfungen kann deutlich kleiner sein als die globale Zitationszahl.
3. **Zwei Arbeiten vergleichen.** Beide speichern und über „Bibliothek“ die Evidenzmatrix öffnen. Für dieselbe These und Messgröße entgegengesetzte Befunde eintragen. Das Werkzeug markiert den Prüfbedarf. Ein Unterschied zwischen zwei Methoden kann die Abweichung erklären.
4. **Eine Aussage kontrollieren.** Unter „Beispielanalysen“ die Studie zur Bearbeitungszeit öffnen. Dem Gegenbeleg folgen und unter „Methodik“ die echte KI-Auswertung prüfen. Beim [Abgleich von vier KI-Aussagen mit den Originalstudien](live-audit.md) lässt sich selbst nachrechnen, was die Prozentangaben bedeuten.
5. **Eine Frage vertiefen.** Der [Lesepfad](lesepfad.md) sucht kostenlos nach passenden Arbeiten und ihren Verbindungen. [DeepSearch](orchestration.md) kombiniert Katalog, Textstellen und Web zu einem Bericht. Die öffentliche Demo zeigt Aufzeichnungen. Wer den privaten Arbeitsbereich einrichtet, kann dort nach Prüfung der Frage einen kostenpflichtigen Lauf starten.
6. **Weiterarbeiten.** Literatur als RIS oder BibTeX, Notizen als CSV und einen Bericht als Markdown oder PDF exportieren. Die [zweiseitige Beispielanalyse](../assets/abundance-report.pdf) eignet sich auch als lokale Testdatei für die PDF-Suche.

## Was die Arbeitsprobe belegt

Die Auswahl umfasst drei Stellenanzeigen und vier Projektangebote, recherchiert am 23. Dezember 2026. Sie hilft, technische Entscheidungen zu priorisieren. Sie ist keine repräsentative Arbeitsmarktanalyse. Die Anzeigen können inzwischen geschlossen sein.

| Beobachtung | Im Projekt überprüfbar |
| --- | --- |
| [Qorelo, Berlin](https://jobs.ashbyhq.com/qorelo/1a2a0e6f-08ab-4d71-a8b1-e8c198970d1f) fragt ausdrücklich nach GitHub oder einem gelösten Suchproblem mit Vorher-Nachher-Zahlen. | [780 Titelanfragen](search.md#extended-corpus) mit BM25 und Hybridsuche vergleichen. Auch die 14 schlechteren Ränge stehen im Ergebnis. |
| [Doctolib, Berlin](https://careers.doctolib.com/jobs/senior-to-senior-staff-ai-engineer-python-x-f-m-65c5b8bb-18dc-46d4-878a-8890eb2d877a/) sucht Erfahrung mit Evaluationsdatensätzen, Qualitätsmessung und Regressionstests. | Die [Referenzfragen](../backend/evals/scholar_de.json) und [321 bewerteten Frage-Titel-Paare](../backend/evals/title_pool_de.json) liegen versioniert vor. Die CI prüft die Vollständigkeit. |
| [Knowunity, Berlin](https://knowunity.com/careers/7247393d-ed7b-4deb-b9a2-858d2a1a2139) verbindet produktive KI mit strukturierten Antworten, Kosten und Latenz. | Der [Live-Vergleich](live.md) dokumentiert Laufzeit, gemeldete Modellkosten, Quellen und Abbrüche der Teilprüfungen. |
| [Fullstack-Projekt, Bonn](https://www.freelancermap.de/projekt/fullstack-developer-m-w-d-react-typescript-und-python-hauptsaechlich-remote) nennt React, TypeScript, FastAPI, PostgreSQL, Playwright, Vitest und pytest. | Die [Browserfälle](../frontend/e2e/) reichen von der Suche bis zur gespeicherten Evidenzmatrix und zum Export. [PostgreSQL](architecture.md) hält Rechercheverlauf und Checkpoints. |
| [GenAI-Projekt, Zürich](https://www.freelancermap.de/projekt/genai-engineer-python-azure) verlangt RAG, Evaluation und Tracing im Betrieb. | Die [Orchestrierung](orchestration.md) legt fest, was bei einer fehlgeschlagenen Suche oder einer unvollständigen Prüfung geschieht. Das System erfasst Messwerte pro Lauf. |
| [Data-Engineering-Projekt, Frankfurt](https://www.freelancermap.de/projekt/senior-aws-ai-und-data-engineer-mit-rag-bedrock-erfahrung-m-w-d-100-prozent-remote-start-01-01-2027) kombiniert Datenpipelines, SQL, Vektorsuche und menschliche Kontrolle. | Die [Datenpipeline](dataset.md) verbindet API, Parquet, DuckDB, SQLite und Vektorsuche. Die Einordnung von Studien in der Matrix bleibt beim Leser. |
| [Vonalab, DACH](https://vonalab.com/karriere/freie-mitarbeit-rag-engineering) fragt nach Testfällen, messbarer Antwortqualität und konkreten Projekterfahrungen, einschließlich Fehlern. | Der [Fallbericht](live.md#diagnosing-a-supported-but-inaccurate-sentence) zeigt, wie ein Modell eine falsche Einheit aus einer Sekundärquelle übernehmen konnte und welche Prüfungen daraus entstanden. |

## Was ein Auftraggeber unterscheiden können sollte

| Frage | Heutiger Stand |
| --- | --- |
| Wie aufwendig ist eine erste Prüfung? | Die öffentliche Vorschau läuft ohne Konto und bezahlten Dienst. Das Frontend enthält 1.008 Publikationen, der lokale Suchserver 26.000 mit 203.944 Zitationsverbindungen. Für den [Atlas](atlas.md) wurden 6.808.154 Werke mit 16.840.305 Zitationsverbindungen aufbereitet. Er lässt sich separat aufbauen. |
| Wo bleiben vertrauliche Inhalte? | Bibliothek, eigene Notizen und PDF-Inhalte bleiben im Browser. Suchanfragen erreichen den eigenen Server. Die externe Suche nutzt Crossref. Eine abgeschickte private Recherche nutzt OpenRouter und Tavily. |
| Was passiert bei einem Ausfall? | Fällt der konfigurierte Katalog aus, bieten Trefferliste und Zitationsnetz einen neuen Versuch an. Nur die Demo ohne konfigurierte Adresse kann zur gekennzeichneten Beispielauswahl wechseln. Der Lesepfad meldet fehlende Teilsuchen. DeepSearch zeigt, welche Aussagen ungeprüft blieben. |
| Was fehlt für den Einsatz in mehreren Teams? | Der private Bereich verwendet ein gemeinsames Passwort und einen gemeinsamen Verlauf. Vor einem Mehrmandantenbetrieb braucht es getrennte Benutzer, Zugriffsrechte, Löschregeln und Betriebskontrollen. |

## Grenzen und nächste Validierung

- Der [Datenbestand](dataset.md) enthält Metadaten. Häufig zitierte Arbeiten sind überrepräsentiert, Teile des Zitationsnetzes fehlen. Eine systematische Vollerhebung setzt weitere Fachdatenbanken und dokumentierte Auswahlregeln voraus.
- Die [deutschen Fragen](search.md#pooled-title-relevance) decken ein Beispiel je Fachgebiet ab. Drei Durchläufe desselben Sprachmodells bewerteten nur die Titel. Als nächster unabhängiger Test sollten Forschende eigene Fragen mitbringen und Fundstellen anhand der Originalarbeiten bewerten.
- Die PDF-Suche zeigt Textpassagen mit Seitenbezug. Die Matrix gruppiert die Eingaben der Lesenden. Sie extrahiert keine klinischen Ergebnisse oder Kausalurteile.
- Bei einem Pilotprojekt mit einer Forschungsgruppe wären Zeit bis zur ersten brauchbaren Quelle, Anteil relevanter Titel unter den ersten fünf Treffern und korrekt übertragene Messwerte sinnvolle Abnahmekriterien. Das Repo berichtet nur bereits gemessene Werte.

[Zum Einstieg](../README.md) · [Daten und Grenzen](dataset.md) · [Suchverfahren](search.md) · [Modelltests](live.md)

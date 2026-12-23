import type { PublicResearchReport } from './types'

// Editorial example. The public report reader uses fixed examples.
export const exampleReport: PublicResearchReport = {
  inquiry_id: 'technology-ai-coding',
  title: 'Machen KI-Assistenten Entwickler produktiver?',
  completed_at: '2026-12-23T12:00:00Z',
  confidence: 'medium',
  summary:
    'Bei klar umrissenen Aufgaben kann KI die Entwicklung deutlich beschleunigen. In vertrauten, komplexen Projekten brauchten erfahrene Entwickler mit KI teils länger.\n\nUnsere Empfehlung: Erst im eigenen Team testen und neben der Bearbeitungszeit auch Fehler und Nacharbeit messen.',
  claims: [
    {
      id: 'speed',
      statement: 'Für eine klar definierte Aufgabe brauchte die Gruppe mit Copilot 55,8 % weniger Zeit.',
      evidence_ids: ['peng'],
      confidence: 'medium',
      counter_evidence: [
        {
          summary:
            'Bei echten Aufgaben in gewachsenen Open-Source-Projekten beobachtete METR den gegenteiligen Effekt.',
          impact: 'high',
          evidence_ids: ['metr'],
        },
      ],
      uncertainty_notes: [
        'Alle Teilnehmenden sollten einen HTTP-Server in JavaScript entwickeln. Die Studie lässt offen, wie viel Zeit die spätere Wartung kostet.',
      ],
    },
    {
      id: 'throughput',
      statement: 'In drei Feldexperimenten erledigten Entwickler mit KI rund 26 % mehr Aufgaben.',
      confidence: 'medium',
      evidence_ids: ['cui'],
      counter_evidence: [],
      uncertainty_notes: [
        'Die Schätzung fasst Daten von 4.867 Personen zusammen. Die Ergebnisse variieren zwischen den Unternehmen. Mehr erledigte Aufgaben allein belegen keine höhere Codequalität.',
      ],
    },
    {
      id: 'experience',
      statement: 'Erfahrene Open-Source-Entwickler brauchten in einem Versuch mit KI 19 % mehr Zeit.',
      evidence_ids: ['metr'],
      confidence: 'high',
      counter_evidence: [
        {
          summary:
            'Spätere Messungen deuteten auf Zeitgewinne hin. METR hält die neue Stichprobe wegen möglicher Selbstselektion für wenig aussagekräftig.',
          impact: 'medium',
          evidence_ids: ['update'],
        },
      ],
      uncertainty_notes: [
        'Der Versuch betraf Werkzeuge von Anfang 2025 und Entwickler, die ihre Projekte sehr gut kannten. Der Befund lässt sich nur eingeschränkt auf heutige Modelle übertragen.',
      ],
    },
  ],
  evidence: [
    {
      id: 'peng',
      title: 'Peng et al. · GitHub Copilot im kontrollierten Experiment',
      url: 'https://arxiv.org/abs/2302.06590',
      published_at: '2023-02-13',
      relation: 'supports',
      source_kind: 'academic',
      is_primary: true,
    },
    {
      id: 'cui',
      title: 'Cui et al. · Drei Feldexperimente in Entwicklungsteams',
      url: 'https://blueprintlabs.mit.edu/research/the-effects-of-generative-ai-on-high-skilled-work-evidence-from-three-field-experiments-with-software-developers/',
      relation: 'supports',
      source_kind: 'academic',
      is_primary: false,
    },
    {
      id: 'metr',
      title: 'Becker et al. · KI in der Open-Source-Entwicklung',
      url: 'https://arxiv.org/abs/2507.09089',
      published_at: '2025-07-12',
      relation: 'challenges',
      source_kind: 'academic',
      is_primary: true,
    },
    {
      id: 'update',
      title: 'METR · Grenzen der Folgestudie und neues Studiendesign',
      url: 'https://metr.org/blog/2026-02-24-uplift-update/',
      published_at: '2026-02-24',
      relation: 'context',
      source_kind: 'other',
      is_primary: true,
    },
  ],
  open_questions: [
    {
      question: 'Bleibt der Zeitgewinn nach der Codeprüfung bestehen?',
      why_it_matters: 'Eine schnelle erste Lösung kann zusätzliche Arbeit für das übrige Team verursachen.',
      suggested_next_step:
        'Im Pilotversuch die Zeit vom Arbeitsbeginn bis zur Freigabe und die Zahl der Korrekturschleifen erfassen.',
    },
    {
      question: 'Welche Aufgaben profitieren im eigenen Team?',
      why_it_matters:
        'Ein einzelner Durchschnitt kann Zeitgewinne bei Routineaufgaben und Verzögerungen bei komplexen Änderungen verdecken.',
      suggested_next_step:
        'Vergleichbare Aufgaben mit und ohne Assistenz bearbeiten lassen. Neue Funktionen und Wartungsarbeiten getrennt auswerten.',
    },
  ],
  markdown: '',
}

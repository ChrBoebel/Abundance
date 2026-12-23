import { exampleReport } from './example-report'
import type { PublicResearchReport } from './types'

const hybrid: PublicResearchReport = {
  inquiry_id: 'hybrid-work',
  title: 'Halten zwei Tage Homeoffice Fachkräfte im Team?',
  completed_at: '2026-12-23T12:00:00Z',
  confidence: 'medium',
  summary:
    'Bei Trip.com kündigten Beschäftigte mit zwei Tagen Homeoffice pro Woche seltener. Ihre Leistungsbewertungen blieben vergleichbar. Wie gut neue Kollegen im Team lernen, hängt auch davon ab, wen sie im Büro antreffen.\n\nUnsere Empfehlung: Gemeinsame Bürotage für Mentoring nutzen und im Pilotversuch sowohl Kündigungen als auch die Einarbeitungszeit beobachten.',
  claims: [
    {
      id: 'retention',
      statement: 'Der Anteil der Kündigungen sank im Versuch von 7,2 auf 4,8 Prozent.',
      evidence_ids: ['trip'],
      confidence: 'high',
      counter_evidence: [],
      uncertainty_notes: [
        'Die Differenz beträgt 2,4 Prozentpunkte. Der sechsmonatige, randomisierte Versuch umfasste 1.612 Beschäftigte eines einzelnen chinesischen Unternehmens.',
      ],
    },
    {
      id: 'performance',
      statement: 'Über zwei Jahre zeigten die Leistungsbewertungen keine messbare Verschlechterung.',
      evidence_ids: ['trip'],
      confidence: 'medium',
      counter_evidence: [
        {
          summary:
            'Leistungsbewertungen erfassen nicht jeden Lerneffekt. In einer anderen Studie erhielten Entwickler in räumlicher Nähe zu ihrem Team mehr Feedback zu ihrem Code.',
          impact: 'medium',
          evidence_ids: ['proximity'],
        },
      ],
      uncertainty_notes: [
        'Die Untersuchung zum Feedback vergleicht räumliche Nähe und Distanz. Sie bestimmt keine optimale Anzahl an Bürotagen.',
      ],
    },
    {
      id: 'coordination',
      statement:
        'Beim Wechsel zu vollständiger Fernarbeit arbeiteten Teams bei Microsoft stärker in getrennten Gruppen.',
      confidence: 'medium',
      evidence_ids: ['networks'],
      counter_evidence: [],
      uncertainty_notes: [
        'Die Daten stammen aus der ersten Hälfte des Jahres 2020. Eine vollständig verteilte Belegschaft ist nur bedingt mit einem hybriden Team vergleichbar.',
      ],
    },
  ],
  evidence: [
    {
      id: 'trip',
      title: 'Bloom, Han & Liang · Hybridarbeit bei Trip.com',
      url: 'https://www.nature.com/articles/s41586-024-07500-2',
      relation: 'supports',
      source_kind: 'academic',
      is_primary: true,
    },
    {
      id: 'proximity',
      title: 'Emanuel, Harrington & Pallais · Räumliche Nähe und Feedback',
      url: 'https://www.nber.org/papers/w31880',
      relation: 'challenges',
      source_kind: 'academic',
      is_primary: true,
    },
    {
      id: 'networks',
      title: 'Yang et al. · Zusammenarbeit bei Microsoft',
      url: 'https://www.nature.com/articles/s41562-021-01196-4',
      relation: 'context',
      source_kind: 'academic',
      is_primary: true,
    },
  ],
  open_questions: [
    {
      question: 'Wer profitiert im eigenen Unternehmen besonders?',
      why_it_matters:
        'Lange Anfahrtswege und die Art der Aufgabe können beeinflussen, wie attraktiv das Angebot ist.',
      suggested_next_step:
        'Vor dem Pilotversuch anonym nach Pendelzeit und gewünschter Präsenz fragen. Die Ergebnisse nach Tätigkeitsbereich auswerten.',
    },
    {
      question: 'Erhalten neue Teammitglieder genug Feedback?',
      why_it_matters: 'Zwei Personen können dieselbe Zahl an Bürotagen haben, ohne sich je zu begegnen.',
      suggested_next_step:
        'Gemeinsame Tage für Tandems vereinbaren und die Zeit bis zur ersten selbstständig gelösten Aufgabe vergleichen.',
    },
  ],
  markdown: '',
}

const service: PublicResearchReport = {
  inquiry_id: 'customer-support',
  title: 'Wann hilft KI im Kundenservice?',
  completed_at: '2026-12-23T12:00:00Z',
  confidence: 'medium',
  summary:
    'Mit KI-Unterstützung lösten Servicekräfte mehr Anliegen pro Stunde. Besonders stark profitierten weniger erfahrene Kollegen. Bei bereits frustrierten Kunden kann eine schnelle, vorformulierte Antwort die Stimmung weiter verschlechtern.\n\nUnsere Empfehlung: Mit der Einarbeitung beginnen und nach gescheiterten Bot-Gesprächen die persönliche Übernahme priorisieren.',
  claims: [
    {
      id: 'resolution',
      statement: 'Mit KI lösten die Servicekräfte im Schnitt 15 % mehr Anliegen pro Stunde.',
      evidence_ids: ['assist'],
      confidence: 'medium',
      counter_evidence: [],
      uncertainty_notes: [
        'Die Studie untersuchte die schrittweise Einführung bei 5.172 Servicekräften eines Unternehmens. Ein Durchschnittswert sagt wenig über einzelne Teams aus.',
      ],
    },
    {
      id: 'training',
      statement: 'Weniger erfahrene Beschäftigte erzielten die größten Zugewinne.',
      evidence_ids: ['assist'],
      confidence: 'medium',
      counter_evidence: [],
      uncertainty_notes: [
        'Bei besonders erfahrenen und leistungsstarken Beschäftigten beobachteten die Autoren teils leichte Qualitätseinbußen.',
      ],
    },
    {
      id: 'handoff',
      statement:
        'Nach Verständigungsproblemen mit einem Bot verschlechterte KI-Unterstützung bei der Übergabe die Kundenstimmung.',
      evidence_ids: ['handoff-study'],
      confidence: 'medium',
      counter_evidence: [
        {
          summary:
            'Über die Gespräche hinweg verbesserte sich die Stimmung im selben Versuch. Entscheidend war, was der Übergabe vorausging.',
          evidence_ids: ['handoff-study'],
          impact: 'medium',
        },
      ],
      uncertainty_notes: [
        'Das Feldexperiment betraf einen Essenslieferdienst. Gemessen wurde die Stimmung im Chat, keine langfristige Kundenbindung.',
      ],
    },
  ],
  evidence: [
    {
      id: 'assist',
      title: 'Brynjolfsson, Li & Raymond · Generative AI at Work',
      url: 'https://academic.oup.com/qje/article/140/2/889/7990658',
      relation: 'supports',
      source_kind: 'academic',
      is_primary: true,
    },
    {
      id: 'handoff-study',
      title: 'Zhang & Narayandas · KI im Kundenservice eines Lieferdienstes',
      url: 'https://ideas.repec.org/a/inm/ormnsc/v72y2026i1p73-95.html',
      relation: 'challenges',
      source_kind: 'academic',
      is_primary: true,
    },
  ],
  open_questions: [
    {
      question: 'Werden mehr Fälle dauerhaft gelöst?',
      why_it_matters:
        'Ein schneller Abschluss spart wenig, wenn der Kunde am nächsten Tag erneut Kontakt aufnimmt.',
      suggested_next_step:
        'Je Anliegen prüfen, ob innerhalb von sieben Tagen eine weitere Anfrage zum selben Thema eingeht.',
    },
    {
      question: 'Wie gelingt die Übergabe vom Bot an den Menschen?',
      why_it_matters: 'Frustrierte Kunden wollen erkennen, dass jemand ihr Problem verstanden hat.',
      suggested_next_step:
        'Bei Übergaben individuell formulierte Einstiege testen und die Zufriedenheit nach dem Gespräch separat auswerten.',
    },
  ],
  markdown: '',
}

const examples = [
  {
    key: 'entwicklung',
    label: 'Softwareentwicklung',
    thesis: 'KI erhöht die Produktivität',
    report: exampleReport,
  },
  {
    key: 'hybrid',
    label: 'Arbeitswelt',
    thesis: 'Hybride Arbeit verbessert die Teamleistung',
    report: hybrid,
  },
  { key: 'service', label: 'Kundenservice', thesis: 'KI verbessert den Kundenservice', report: service },
]

export const selection = examples.map(({ key, label, report }) => ({ key, label, title: report.title }))

export function exampleFor(key?: string | string[]) {
  return examples.find((example) => example.key === key) ?? examples[0]
}

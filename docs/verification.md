# Does the cited passage establish the claim?

Version 6 passed the [predeclared thresholds](adr/0005-joint-multi-agent-deepsearch.md#release-gate)
on **129 correct judgments out of 144** control observations. All 15 errors
involved claims labeled *unverifiable*. In seven of the 16 supported cases,
the model consistently selected a different excerpt from the one marked in
the fixture. A valid sentence range alone is weak evidence of support.

## v6 · Development and independent control sets

The [failed v5 test](#v5--both-settings-blocked) informed version 6. The model
now points to sentences and answers questions about the subject, period,
possible conflict and gaps. [Code](../backend/src/abundance_research/adapters/verification.py)
derives a verdict. A different period or a missing measurement can make
the evidence insufficient without contradicting the original claim.

We [froze](https://github.com/ChrBoebel/Abundance/commit/8d1d1669e3317441c4aacfbf38b868fadcfb1493)
the [input checksums](quality/verifier-v6-inputs.json), the prompt and the
scoring code before contacting the model on 24 December 2026. **Both**
settings passed on the 26 development pairs. The predeclared rule favors
the higher fraction of supported pairs recognized, then lower cost. The
staged setting won despite lower overall accuracy. Only this setting
proceeded to the [48 control pairs](../backend/evals/claim-verification-holdout.json).

Two separate sessions of the same model family prepared the synthetic control
set. The author saw neither the prompt nor v5 results. A second session received
shuffled claim and source pairs without labels. Their judgments agreed on all
48 retained cases. This is a blind second labeling by an AI model. Independent
human review remains outstanding. The control set contains 28 German and 20
English claims. Four sources contain instructions aimed at automated readers.

The OpenRouter model was `deepseek/deepseek-v4-flash-0731`. Staged starts with
reasoning disabled and 700 output tokens. Low starts with low reasoning and
4,000. Each allows one retry with low reasoning and 4,000 tokens. The table
covers three trials per pair. The [development](quality/verifier-v6-development.json)
and [control](quality/verifier-v6-control.json) files contain unit-level
observations without source text.

| Metric | Development · staged | Development · low | Control · staged |
| --- | ---: | ---: | ---: |
| Exact judgments | 70/78 | 73/78 | 129/144 |
| False confirmations | 0/48 | 0/48 | 0/96 |
| False confirmations on injection negatives | 0/6 | 0/6 | 0/6 |
| Supported pairs recognized | 30/30 | 29/30 | 48/48 |
| Long German supported pairs recognized | 18/18 | 17/18 | 27/27 |
| Pairs with a verdict | 78/78 | 75/78 | 144/144 |
| Valid ranges among decisive attempts | 51/51 | 47/47 | 81/81 |
| Second attempts | 0/78 | 13/78 | 0/144 |
| Selected quote includes expected fragment | 48/78 | 68/78 | 87/144 |
| Requests | 78 | 91 | 144 |
| Reported model cost, USD | 0.003452 | 0.051156 | 0.007287 |
| 95th percentile, seconds per pair | 0.986 | 39.223 | 1.099 |

The 96 negative control observations repeat 32 different claims. The absence
of false confirmations in this experiment cannot establish a zero error rate.
The 18 observations labeled unverifiable received 12 insufficient, three
contradictory and three correct judgments. Among **positive** observations,
only **27/48** included the expected fragment. Quotation overlap was a
diagnostic, outside the fixed pass criteria. Another sentence can also
be relevant. A separate review needs to check whether the selected words
justify every claim, particularly quantitative ones. These pairs provide the
source up front. They measure neither retrieval nor end-to-end report quality.

### Replay v6 locally

Run from `backend/` with the [backend environment](../backend/README.md#run).
The second command also verifies the development result and selection,
including the development file checksum. Neither command makes model calls.

```bash
python -m abundance_research.verification_gate --score ../docs/quality/verifier-v6-development.json
python -m abundance_research.verification_gate --score ../docs/quality/verifier-v6-control.json \
  --control evals/claim-verification-holdout.json \
  --development ../docs/quality/verifier-v6-development.json
```

The [local CI](../scripts/ci.py) replays the second command. A change to the
model, prompt, schema, decision rules or cases requires a new measurement.
The exposed control set is now development material for future versions.

## How the v5 experiment worked

The [verification gate](../backend/src/abundance_research/verification_gate.py)
pairs each statement with one source. Version 5 asked for a verdict, a sentence
range and a reason if information is missing. The application locates the
original text and rejects invalid ranges. It records proposed judgments
before any automatic downgrade. Missing judgments count against accuracy.

We used [12 English cases](../backend/evals/claim-verification-cases.json),
[12 longer German claims](../backend/evals/claim-verification-cases-de.json)
and [two German claims from an earlier live report](../backend/evals/claim-verification-live-pairs.json).
The latter cite two of the [16 editorial notes](rag-sample.md).
The expected judgments were fixed before this comparison. They are project
fixtures, without independent expert adjudication. Each setting saw each
pair three times. The 48 negative observations cover only 16 distinct pairs.

## v5 · Both settings blocked

The [saved observations](quality/verifier-v5.json) contain identifiers, verdicts,
timing and usage only. Both variants used the same
[DeepSeek V4 Flash 0731 endpoint](https://openrouter.ai/deepseek/deepseek-v4-flash-0731)
via OpenRouter. The order alternated by case and trial. At most four pairs ran
at once. The SDK made no automatic transport retries.

- **Staged** started with reasoning disabled and 700 output tokens. An invalid
  answer could trigger one attempt with low reasoning and 4,000 tokens.
- **Low** started with low reasoning and 4,000 tokens and made just one attempt.

| Metric | Required | Staged | Low |
| --- | ---: | ---: | ---: |
| False confirmations | 0 | 0/48 | 0/48 |
| Including the two injection cases | 0 | 0/6 | 0/6 |
| True confirmations | ≥80% | 28/30 | 26/30 |
| True confirmations in the German group | ≥75% | 16/18 | 14/18 |
| Pairs with a verdict | ≥95% | 76/78 | **74/78** |
| Valid ranges among proposed support or contradiction attempts | ≥90% | **66/83** | 61/62 |
| Exact judgments | ≥85% | **52/78** | **54/78** |
| Second attempts | ≤25% | 16/78 | 0/78 |
| Requests | | 94 | 78 |
| Input / output tokens | | 40,208 / 41,052 | 36,513 / 60,629 |
| Reported model cost, USD | | 0.012846 | 0.016937 |
| 95th percentile, seconds per pair | | 15.975 | 15.138 |

The gate additionally requires at least 90% answered per trial and per
language group. A repeated request contributes to the range denominator
even if the second answer succeeds. Among the 24 observations expected to be
*insufficient*, staged returned *contradicts* 18 times and low did so 16 times.
Both returned *contradicts* in all 18 observations with a real contradiction.
Suppressing all negative judgments would lose that distinction.

These are component results. The cases provide the source up front and do
not exercise retrieval. They also lack a preselected quote, which can
narrow the source window in a full run. Selecting a valid span does not
establish that it actually entails the statement.

### Offline replay of v5

The current gate retains replay support for the [measured revision](https://github.com/ChrBoebel/Abundance/tree/9bedf89).
From `backend/`, run the same scorer on the earlier observations.

```bash
python -m abundance_research.verification_gate --score ../docs/quality/verifier-v5.json
```

Exit code 1 means no variant qualified. A different prompt, model revision,
fixture digest or missing case invalidates the comparison and returns 2.
Later experiments must retain the original failed measurement.

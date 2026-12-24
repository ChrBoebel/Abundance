# Does the cited passage establish the claim?

On 24 December 2026 two settings of the v5 verifier each made **zero false
confirmations in 48 negative observations**. Both failed the release test.
The main error was calling an incomplete source a contradiction. A study
that measured an association, for example, leaves the causal claim open.

## What was measured

The [verification gate](../backend/src/abundance_research/verification_gate.py)
pairs each statement with one source. It asks for a verdict, a sentence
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

## Offline replay

Use the [measured revision](https://github.com/ChrBoebel/Abundance/tree/9bedf89)
with the saved file from this page. In the backend environment, run the
following command with the path to the saved observations.

```bash
python -m abundance_research.verification_gate --score ../docs/quality/verifier-v5.json
```

Exit code 1 means no variant qualified. A different prompt, model revision,
fixture digest or missing case invalidates the comparison and returns 2.
Later experiments must retain the original failed measurement.

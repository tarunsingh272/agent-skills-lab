# Pricing Card

Normalize every price to dollars per 1M tokens before comparing runs.

| Component | Input $ / 1M | Output $ / 1M |
| --- | ---: | ---: |
| agent-model | 0.15 | 0.60 |
| judge-model | 0.15 | 0.60 |
| optimizer-model | 0.15 | 0.60 |

Worked examples:

- 7,480 input tokens at $0.15 / 1M costs `7480 / 1_000_000 * 0.15 = 0.001122`
- 884 output tokens at $0.60 / 1M costs `884 / 1_000_000 * 0.60 = 0.0005304`
- Combined cost for that call is `0.0016524`

Common failure mode:

- Mixing per-1K and per-1M prices creates a 1000x error.


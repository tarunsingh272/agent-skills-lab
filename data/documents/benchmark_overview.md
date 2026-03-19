# Benchmark Overview

These metrics summarize an earlier pilot run of the same task suite.

| Regime | Success Rate | Avg Judge Score | Avg Input Tokens | Avg Output Tokens | Median Latency (s) | Avg Tool Calls |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| no-skill | 0.58 | 0.61 | 6120 | 830 | 19.4 | 6.2 |
| full-library | 0.81 | 0.79 | 10440 | 902 | 22.8 | 4.9 |
| retrieved-skill | 0.84 | 0.83 | 7480 | 884 | 17.1 | 4.1 |

Interpretation notes:

- Optimize for task success first.
- Use cost and latency as tiebreakers.
- Retrieved-skill improved both success and efficiency relative to full-library.
- Full-library improved quality but overloaded prompt context.
- The most practical rollout candidate is the regime that keeps the success lift while reducing prompt cost.


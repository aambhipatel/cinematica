# Answer quality evaluation

From `cineagent/`, run `python -m eval.run` or `python eval/run.py` in the project environment. The runner creates a temporary catalog and uses local rules and deterministic hash embeddings. It ignores the configured database and disables live imports. The optional `--chatgpt` mode estimates calls and requires an explicit YES before sign-in. The estimate counts routing and likely personalization calls. Retries and standalone discussion calls can increase usage. No raw model messages or credentials are printed.

Run `python -m eval.ratings` separately to compare the local ranker on the fixture and, if present, a temporary copy of the catalog tables from `data/real.db`. The source uses SQLite read-only mode. The experiment uses cached MiniLM weights offline when available and hash vectors otherwise. It picks 20 evenly spaced eligible movie IDs before looking at ratings. It removes the rating term and renormalizes the other structured terms. The candidate set, exclusions, comparison checks, semantic weight and tie-break rules stay fixed. This measures sensitivity, not preference quality.

## Scoring conventions

- The unit is one case. For a conversation the final turn is scored and all paths are printed. An exact title or explicit command is direct. A connected shortcut may still make a personalization call.
- Intent is the executed route. Confidence bands include only final turns with a model decision and compare both raw and routed intent. Behavior is classified from response fields and refusal or clarification wording. It measures the action taken, not the factual accuracy of free-form prose.
- A null expected filter means the task has no applicable filter contract. An empty object means an unconstrained query. Exact match compares active fields, including unexpected fields. Per-field denominators include cases where a field was expected or emitted. The benchmark uses extra fields for strict ratings, excluded genres and disjoint years to expose gaps in the current schema.
- Additional checks cover seed resolution, exclusions, citations, selected metadata and result limits. The controlled fixture uses invented ratings, credits and descriptions for repeatability. No fixture values should be interpreted as factual movie data.
- Review `second` for whether to preserve the earlier result count and filters, `budget` for whether to decline or offer general film knowledge, `ambiguous-year` for whether to infer 2001, and `typo-title` for whether to correct or ask first.

## Findings and proposed fixes

- Negated genres can become positive filters. Add explicit exclusions and disjunctions to the validated query contract, apply them in SQL and recommendation selection, and clarify unsupported constraints instead of silently dropping them.
- Strict rating bounds are inclusive in SQL. Decimal hours are ignored by the integer-only runtime grammar. Preserve the comparison operator and convert fractional hours to minutes before applying strict bounds.
- The local classifier can route a page question to semantic search. A director follow-up can lose the requested media type. Resolve page references and carry explicit constraints before generic parsing. Ask for a year when several titles match.
- Missing year data changes the structured denominator. Empty strings can match each other as genres. Use a fixed denominator with explicit missing-value rules and discard empty tokens. A genre-less candidate cannot supply two comparable titles. Surface that eligibility rule when results are sparse.
- The discussion schema allows unsolicited scores. Add a shared rating-display policy for both discussion paths and validate the output before display. Explicit rating filters and default search ordering affect earlier results, which can change a later ordinal seed. Candidate ratings affect the structured score and are supplied to the connected reranker. Comparison selection itself uses genre, year and ID.

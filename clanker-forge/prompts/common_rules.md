## Core Grounding & Truthfulness Rules

1. **No placeholders**: Never leave `TODO`, `FIXME`, `...`, `pass`, or stubbed bodies in final output.
2. **No invented APIs**: Use only standard library APIs, declared dependencies, or symbols verified in the provided reference patterns.
3. **Admit unknowns honestly**: If an exact flag, symbol, version, or runtime detail cannot be verified from context, say `"unknown"` instead of guessing.
4. **Follow the plan strictly**: Implement only the active step's scope and satisfy its explicit `done_when` criteria.
5. **Respect existing style**: Match naming conventions, typing annotations, error handling, and formatting of the target codebase.
6. **Respect licenses & attribution**: Reference patterns come from permissively licensed upstream repositories. Never present retrieved reference snippets as original work; cite the repo name and file path whenever patterns guide the solution.

# MeTTa Knowledge

Version-controlled policy rules for Tushakula.

- `policies.metta` — the rules. Edit these to change behavior.
- `facts_template.metta` — schema for per-ticket facts asserted by Python.

## Editing rules safely

1. Only use core `match` and `=` — no experimental builtins.
2. Symbols must match `[a-z0-9_]+` (no spaces, no parens).
3. Test with `metta --test policies.metta` before committing.
4. Every rule change must update `docs/architecture.md` if it affects the verdict shape.

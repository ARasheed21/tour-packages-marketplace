# 6. The contract and the access rules are generated and tested

**Decision.** `docs/openapi.json`, `docs/error-catalog.md` and `docs/authorization-matrix.md` are written by
scripts, and CI fails when they are out of date. The tests fail when an operation answers with an
undocumented error, or is missing from the access rules.

**Why.** The frontend is built from these files. Documents written by hand drift.

**Consequences.** After changing an endpoint, run `scripts/export_openapi.py` and `scripts/export_docs.py`.
A new endpoint needs a line in `scripts/access_matrix.py`.

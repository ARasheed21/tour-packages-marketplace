# 4. Keyset pagination

**Decision.** Lists return an opaque `next_cursor` instead of page numbers. Only admin lists
also return a `total`.

**Why.** Pages stay correct and fast while rows are added, however far someone scrolls.

**Consequences.** There is no "jump to page 7", and `prev_cursor` is always null for now. A cursor belongs
to one sort order. Using it with another is `422 INVALID_CURSOR`.

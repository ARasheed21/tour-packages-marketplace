# 2. Row locks for places and statuses

**Decision.** Everything that changes places, statuses or ratings first locks the rows with
`SELECT ... FOR UPDATE`, always in the order provider, tour, tour date, booking, review. An account
that is being suspended is locked before all of them.

**Why.** Two people booking the last place must not both get it. Locks make the second one wait and
then see the truth. Checks in the database (`reserved_capacity <= capacity`) are the last line of defence.

**Consequences.** New code must keep the order, or requests can deadlock. Work that is slow, such as
decoding and storing an image, happens before the lock is taken.

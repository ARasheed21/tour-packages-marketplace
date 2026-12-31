# 22. Safe releases: staging first, a button, and a way back that is tested

**Decision.** `main` goes to a staging site. A button moves a commit that passed there to the branch `live`, which the live site follows. Every pull request proves that the version that is live still works after its migrations and with its API.

**Why.** Every merge went to the visitors at once, before the second CI run, and nothing looked at the site afterwards. "Migrations only add things" and "don't break the API" were rules that people had to remember.

| Before | Now |
| --- | --- |
| A merge is live | A merge is on staging. A person decides about live |
| Nothing looks after a deploy | A test books a tour on staging, and reads on live |
| "A rollback works" was a promise | CI runs the live version on the new database |
| A breaking change of the API was found in review, or not | A check compares it with what is live |
| Coverage unknown | Shown, and it can't fall below a number |

**Choices.**

- **The hosts follow a branch.** Railway and Cloudflare can do that by themselves, so GitHub, whose workflows are public, holds no key of either.
- **A button, not automatic.** The test on staging finds what is broken, not what is wrong. Someone should look.
- **The release goes forward only.** Going back is another way, [Railway's rollback](../runbooks/rollback.md), because it takes the old image and needs no build.
- **The same short test everywhere**: in CI for the old version, on staging, and on live, where it can only read. It says which version it saw, because a deploy that never happened would look like a good one.
- **It asks for addresses nobody asked for before.** Cloudflare keeps public answers for a day and gives them out while the API is broken. That is good for visitors, and it would hide the fault from the test.
- **Staging has its own Neon project and made-up data.** A copy of the real data would put real people into a place with weaker rules.

**Rejected.**

- **A canary**, a few percent of visitors on the new version. With this few visitors it would take days to see a difference, and Railway's free plan runs one copy.
- **A staging site for each pull request.** Better, but each needs a service of its own, and the free plan allows three.
- **Rolling back automatically.** A short network problem would undo a good release. The test fails loudly, and a person decides within minutes.

**Consequences.**

- API and website still don't change in the same second. The contract check is what makes that safe.
- Live can lag behind `main`. The backup's scripts and the workflows run from `main`.
- To drop a column takes two releases.

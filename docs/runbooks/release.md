# Releasing

A merge to `main` goes to the [staging site](staging.md). A person then brings it to the live site with a button. Why: [ADR 22](../adr/0022-safe-releases.md).

## Every release

1. Merge the pull request. **Actions → Staging** starts by itself: it waits until the staging site runs the commit, then books a tour there. It takes about 3 minutes, and CI on `main` 25 to 35, because it now measures which lines the tests run. Both have to be green.
2. Look at the change yourself on <https://tour-packages-staging.ara4eed21.workers.dev>.
3. **Actions → Release → Run workflow**, on `main`. Leave the field empty for the newest commit, or paste the 40 characters of an older one that isn't live yet.
4. The run must end green. It tried once more whether the version that is live now could come back, moved the branch `live`, waited until the live site runs the commit, and read a few pages there. It never writes anything on live.

If it is red, the summary says so, and GitHub emails the person who started it:

| The run says | Do |
| --- | --- |
| `Not released: …` | Nothing changed. The text names the reason. A commit whose CI or Staging run isn't green can't go live: fix it, or choose an older commit |
| The job **way_back** failed | Nothing changed. A rollback from this commit to what is live would not work, or it breaks the API. That can happen when several merges are released one by one. Release them in one go, or see the two parts below |
| `… is not live after 1200 s` | Look at the deployment in Railway or the build in Cloudflare. The version before still runs. Once it is through, start the job **check** again |
| `the list of tours: 500 instead of 200`, or another page | The new version is live and broken: [roll back](rollback.md) |

To see what is live: `curl https://tour-packages-marketplace-production.up.railway.app/health`, or the branch `live`.

Never push to `live` by hand: nothing would be checked.

## A change that breaks the contract

People keep a page open for hours, and the API and the website don't go live in the same second. So the check **breaking** compares the API's description with the one that is live, and fails when something that exists is removed or becomes stricter.

Usually split it: add the new part, release, move the website over, release, then remove the old part. For that last step, and when nobody uses the part, put the label `breaking-change` on the pull request, and say in its text who could still use it. The check then only reports. For the release, tick **It removes something from the API on purpose**.

## A change of the database

The check **rollback** lets the live version fill a database, runs the new migrations on it, and starts the live version again. It fails when there would be no way back. Split the change: add now, remove in a later release, once no version you may go back to reads the old part.

## Test coverage

CI fails below the number in `backend/pyproject.toml` (`fail_under`) and in `frontend/vite.config.ts` (`thresholds`). Add the missing test. When the number has grown for good, raise the limit.

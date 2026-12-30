# Load tests

They answer how many requests the API copes with, what happens above that, and what ran out first. Everything runs on one machine in Docker: [infra/load](../../infra/load). **There is no setting to point them at the live site.** A test there would use up the free hours of the database and get visitors refused. Why it is built like this: [ADR 19](../adr/0019-load-tests.md).

## When they run

| What | When | How long |
| --- | --- | --- |
| `short` | Every Monday, and when a pull request changes the lab | About 10 minutes |
| `full`, three times old and new in turn | Each push to a branch whose name starts with `load/` | About an hour |
| `soak`, 30 minutes of steady load | The same | About 40 minutes |
| `copies`, one copy of the API and two in turn, three times | By hand | About an hour |

Or by hand: GitHub → Actions → **Load tests** → Run workflow. The report is on the run's page, and its graph is under Artifacts.

On your own machine, with Docker, openssl and 4 CPUs (close the browser first):

```
python3 infra/load/lab.py short
python3 infra/load/lab.py full --old origin/main
python3 infra/load/lab.py down
```

## Reading a report

- **Within the targets** means: 95% of the tour lists and of the tour pages under 500 ms, fewer than 0.5% refused or broken, and all requests sent on time. The limit is the highest rate for which that holds.
- **Passed** in `short` and `soak` is about 20 mixed requests a second, not about the limit. Only `full` looks for that.
- **Refused** is a 503 with `Retry-After`: the API is full and says so at once. **Broken** is every other 5xx, or no answer. **Unexpected** is a 4xx that nobody should have got: then the lab is wrong, not the API.
- **Good answers a second** should stay level above the limit. If they fall, the API is busy with work that nobody waits for any more.
- **Compare only inside one report.** Another machine gives other numbers, and a difference under 10% means nothing.
- "Not valid" means that k6 needed too much CPU itself, or that nobody could see how much. The run says nothing about the API; start it again.

## When a run is red

1. **"A rule is broken"**: places or bookings don't add up after the load. That is a real fault, whatever the speed. Start here.
2. **"The API ended"**: it crashed or ran out of its 0.5 GB.
3. **`short` misses the targets.** Start it once more. If it fails again, run `full` with `old` set to the last commit that was fine, and look at which step the two part.

## Finding what runs out first

1. In the report, see which one is at its end at the limit: the API's CPU (100%), the database's CPU, or the connections (15).
2. For the API's CPU, record a profile just below the limit. It needs [py-spy](https://github.com/benfred/py-spy) (`pip install py-spy`) and, except as root, `sudo`:

   ```
   python3 infra/load/lab.py prepare
   python3 infra/load/lab.py profile --rate 18
   ```

   `infra/load/.lab/out/profile-new.txt` opens in <https://www.speedscope.app>.
3. Fix the largest cause only, on a branch `load/...`, and let `full` compare. Two fixes at once hide which one helped.

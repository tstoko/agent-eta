# @agent-eta/local-predictor

The duration predictor of [`eta_predictor`](../predictor) 0.2.0 (`similarity_survival_v1`) in
TypeScript, so that the browser extension can forecast on the device, from locally collected
history, without an account or a server. The algorithm is specified in
[`docs/predictor.md`](../../docs/predictor.md); the public types are in
[`src/types.ts`](src/types.ts).

Pure and deterministic, with no runtime dependencies and no browser, Node or site APIs. It never
changes its input.

## Use

```ts
import { forecast, type Observation, type TaskContext } from "@agent-eta/local-predictor";

const { remaining, reason, detail, cohortLevel } = forecast(context, history, [0.5, 0.8, 0.9]);
// remaining: [{ q: 0.5, seconds: 41.2 }, ...], in the order requested
```

- **No forecast** is an ordinary answer: every `seconds` is `null`, and `reason` and `detail` say
  why. A single quantile can also be `null` when history does not reach that far.
- **Unknown** is `null` (or an absent key). It never equals anything. `""` is a known value.
- **Times** are milliseconds since the epoch, durations are active seconds.
- **Settings** override `DEFAULT_CONFIG` key by key.
- **Errors** are thrown for input the Python engine also refuses: a negative elapsed time, two
  usable observations with one id, a time that is not a finite number, a misspelt or mistyped
  setting, a fractional cohort size, and `shrinkageStrength: 0` with a neighbour model of unmeasured
  speed. Observations whose duration is not finite and positive are ignored.

The history is read and sorted on every call. One forecast over 5,000 observations took 12 to 17 ms
(median, Node 26, Apple M2), against 12 to 17 ms for the Python engine on the same histories:

```bash
node packages/local_predictor/tests/bench.ts
```

## Equivalence with the Python engine

From the repository root, `make web-check` runs:

- every case of [`golden.json`](../../tests/fixtures/predictor/golden.json) (relative tolerance
  1e-9, no case skipped, fails on another predictor version);
- every case of [`differential.json`](../../tests/fixtures/predictor/differential.json), recorded
  from the Python engine over randomised histories, comparing all output fields;
- tests of properties that must hold for any input.

The differential file comes from a seeded generator. Regenerate it after a deliberate change of the
algorithm, together with `golden.json` and `PREDICTOR_VERSION`:

```bash
PYTHONPATH=packages/predictor/src uv run --no-sync python tests/fixtures/predictor/generate_differential.py
```

To compare far more cases than are committed (about 24,000 here, not to be committed):

```bash
PYTHONPATH=packages/predictor/src uv run --no-sync python tests/fixtures/predictor/generate_differential.py --seed 1 --worlds 2000 --per-world 12 --out /tmp/differential.json
```

```bash
DIFFERENTIAL_FIXTURE=/tmp/differential.json npm test -w @agent-eta/local-predictor
```

### What had to be reproduced

| Difference between the languages | Here |
|---|---|
| `numpy.sum` adds pairwise, Python's `sum` compensates | both reimplemented (`numeric.ts`) |
| Python orders strings by code point, `<` by UTF-16 unit | code point order |
| JavaScript engines round `log` less exactly than C libraries, and the last bit can decide which neighbour model wins a tie | correctly rounded `log` and `log1p` for that ranking (`log.ts`) |
| `rows[-size:]`, negative sizes, `0 or 0.0` | the same results, including for `-0` |

### Where results can still differ

- **The last digits.** `exp`, `expm1`, `log` and `log1p` differ between JavaScript and C libraries by
  one unit in the last place, and `numpy.interp` uses a fused multiply-add on arm64. The largest
  relative difference seen was 7.5e-12. A remaining time that is tiny next to the elapsed time
  (microseconds after minutes) loses precision to cancellation in both engines.
- **`cohortLevel` exactly at the minimum.** The level is chosen with `nEff >= minimum`, without a
  tolerance, and Python computes `sum ** 2` with the C library's `pow`, which on macOS is not always
  `x * x`. A single completion can then count as 0.9999999999999999 in Python and 1 here. Seen only
  with `minEffectiveSampleSize: 1`: 2 of about 145,000 randomised cases. No number is affected.
- **Python on other machines** has its own C library and numpy build, and the same kind of
  last-digit differences.
- **Invalid settings** of the wrong type are refused at once here; Python fails when it first uses
  them.

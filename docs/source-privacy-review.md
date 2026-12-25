# Privacy review of imported sources

Reviewed 2026-12-24 against catalogue version 1 and the parsers in `packages/data_sources`. It covers what the import does with personal
data. Licences and approvals are recorded in [`catalogue.toml`](../packages/data_sources/src/eta_data_sources/catalogue.toml).

**This is a technical review, not legal advice.** The approvals were given by the project owner. Nobody with legal training has checked them.

## Every source

| question | answer | evidence |
|---|---|---|
| Can prompts, answers, reasoning or tool input and output get in? | No. Parsers build records from named fields. An unknown field is not read | `parsers/`, marker tests in `test_parsers.py`, `test_pipeline.py` |
| Free text in a field that is read? | Longer than 80 characters (model names 120): dropped. Shorter: kept if it looks harmless | `short()`, `HistoryRecord` |
| Email addresses, keys, home folders in such a field? | The record is quarantined; only a reason and a digest are kept | `validate.py` |
| Identifiers of people and sessions? | Stored as shortened SHA-256 digests | `h()` in `parsers/base.py` |
| Can text of the source reach a log or the console? | Not since this review, see below | `test_whatever_a_field_holds_is_a_record_or_a_rejection` |
| Does it mix with workspace data? | No. Separate tables, never read by the live forecast | `test_import_never_touches_workspace_tables` |
| Downloads without asking? | Only `eta-data fetch`, for approved sources, with a pinned hash | `cache.py` |

**Remaining risk:** the digests are not salted. The approved sources only publish pseudonyms, but somebody who has the source can match a record to it.
Do not import a source with real user names this way.

## Approved for research, derived models and small samples

None of them is approved for hosted production or for pooling with customer data.

| source | about people | upstream protection | what we keep about people | open point |
|---|---|---|---|---|
| `harvard_freeinference` | Users of a research gateway | No message text; accounts and providers pseudonymised | A digest per account; times of requests | Times of day can show when somebody worked |
| `uw_syfi_tracelab` | Developers using coding agents | Pseudonyms; tool inputs removed | A digest per user; times, sizes, tool names | Few participants, so habits may be recognisable to people who know them |
| `agenttrace` | None: benchmark tasks run by the authors | Not needed | Hardware names and a digest per run | The dataset contains prompts and output; the parser does not read them |

## Not approved

`exgentic_*` and `trace_commons` have the status `review_required`. Import, download, samples and training refuse them. The
Exgentic parser only runs on a hand-written file.

## Found and fixed in this review

- A timestamp that is not one ended the import with an error quoting the field. Whatever a source had there was printed on the console.
  Such fields now count as missing, and any other parser error names only the line and the kind of error.
- Finish reasons were kept without the check for sensitive values.
- Infinite and very large numbers were stored, or ended the import.

## Withdrawing a source

```bash
uv run eta-data withdraw uw_syfi_tracelab --reason "asked by the publisher" --delete-records
```

It stops imports, and every snapshot and evaluation that contains the source becomes invalid. `eta-data ledger` shows, for every source,
its rights and decisions, imports, snapshots, evaluations and files.

What the command cannot do:

1. **Change the repository.** It lists the files: the sample under `tests/fixtures/sources`, reports under `docs/evaluations`, and downloads.
   They also stay in the Git history.
2. **Change the catalogue.** Set `rights_status` there as well, or the next database starts with the old approval.
3. **Undo decisions based on it.** The predictor's default settings were chosen by comparing them on `uw_syfi_tracelab`
   ([ADR 0005](adr/0005-predictor-quality.md)). If that source is withdrawn, somebody has to decide whether they may stay.

## Before a new source is approved

1. Licence and terms at the pinned revision, with where they are stated.
2. Who the data is about, whether they knew, and what the publisher removed.
3. Every field the parser reads, and why. Free text needs a list of permitted values.
4. Whether pseudonyms can be resolved, alone or together with a source that is already here.
5. A test with markers in every content field, and a sample without content.
6. For which uses, by whom and when it was approved. A new row in the tables above.

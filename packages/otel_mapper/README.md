# universal-eta-otel

Sends OpenTelemetry GenAI spans to an ETA server as canonical events with `source_type`
`otel_imported`, live from a Python process or from an OTLP JSON file. Import name: `eta_otel`.
Metadata only: prompts, completions, tool arguments and results are never copied.

Mapped against the OpenTelemetry GenAI semantic conventions release **v0.1.0**
([open-telemetry/semantic-conventions-genai](https://github.com/open-telemetry/semantic-conventions-genai),
commit `d0e74ba`). Not published to PyPI; install from a checkout of this repository:

```bash
pip install /path/to/repo/packages/py_sdk /path/to/repo/packages/otel_mapper          # file import
pip install /path/to/repo/packages/py_sdk "/path/to/repo/packages/otel_mapper[sdk]"   # live processor
```

Import a file (the format the OpenTelemetry Collector's `file` exporter writes: one OTLP JSON
request, or one per line):

```bash
eta-otel import traces.jsonl --url http://127.0.0.1:8000   # --api-key, or ETA_API_KEY
eta-otel import traces.jsonl --dry-run                     # count, send nothing
```

Or send from a running process:

```python
from eta_otel.live import EtaSpanProcessor
from universal_eta import Client

tracer_provider.add_span_processor(EtaSpanProcessor(Client("http://127.0.0.1:8000")))
```

In a `uv` project use `uv add --editable` with both paths. Install `py_sdk` in the same command as this package: on its own the installer would look for
`universal-eta` on PyPI, which is not this project.

The capability declaration is in `eta_otel.CAPABILITIES`. The
[developer guide](../../docs/developer-guide.md) says what is mapped and what cannot be seen;
[ADR 0008](../../docs/adr/0008-m5-developer-integrations.md) records why. Tested with
opentelemetry-sdk 1.46.2.

## Licence

Apache-2.0; see `LICENSE` and `NOTICE` in this package.

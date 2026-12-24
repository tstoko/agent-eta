"""What spans following the GenAI conventions can tell, and what they cannot."""

from universal_eta.integrations import Capabilities

CAPABILITIES = Capabilities(
    source="OpenTelemetry GenAI spans",
    observes=frozenset(
        {
            "model_identity",
            "run_start",
            "run_finish",
            "tool_spans",
            "agent_spans",
            "dependencies",
            "tokens",
        }
    ),
    conditions=(
        "model, provider, agent, tool and token values only where the instrumentation sets them",
        "run start and finish only for traces whose root span is in the same data",
        "dependencies only from a link with the attribute eta.dependency = true",
        "failure from span status ERROR or error.type",
        "cancellation from error.type or a recorded exception; the live processor also sees a "
        "cancellation or interrupt that is ending the span",
        "observed_at is the span's own time; when the server received it is its received_at",
        "one trace captured live and again from a file agrees only if the identifying "
        "attributes are set when each span is created; differing events are refused as conflicts",
    ),
    cannot=(
        "costs",
        "waiting, blocking, retries and queueing: the conventions do not describe them",
        "scheduling dependencies from parent and child spans or ordinary links",
        "an error the instrumentation did not record on the span (status, error.type or an "
        "exception event): recorded as completed",
        "a cancellation the instrumentation did not record, in an imported file: recorded as "
        "completed (OpenTelemetry Python never records CancelledError)",
        "a span that never ends: live capture leaves its task running, and a file does not "
        "contain it",
    ),
)

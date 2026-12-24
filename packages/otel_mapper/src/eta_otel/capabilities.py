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
        "cancellation from error.type or a recorded exception; the live processor also sees an "
        "exception that is ending the span",
    ),
    cannot=(
        "costs",
        "waiting, blocking, retries and queueing: the conventions do not describe them",
        "scheduling dependencies from parent and child spans or ordinary links",
        "a cancellation the instrumentation did not record, in an imported file",
    ),
)

"""Source-specific parsers. Register new parsers in ``PARSERS``."""

from eta_data_sources.parsers.agenttrace import AgentTraceParser
from eta_data_sources.parsers.base import Parsed, ParseItem, Parser, Rejection, open_lines
from eta_data_sources.parsers.exgentic import ExgenticChatV2Parser
from eta_data_sources.parsers.freeinference import FreeInferenceParser
from eta_data_sources.parsers.syfi import SyfiParser

PARSERS: dict[str, type[Parser]] = {
    p.parser_id: p
    for p in (FreeInferenceParser, SyfiParser, AgentTraceParser, ExgenticChatV2Parser)
}

__all__ = ["PARSERS", "ParseItem", "Parsed", "Parser", "Rejection", "open_lines"]

"""Shared LLM layer. The LLM only classifies, explains, drafts, or turns words into validated JSON; every number it writes is checked.
base: endpoint call and token helpers (the old core.llm module); numcheck: number_check; tiers: tier registry and est_cost;
calls: call policy with retries, token/latency capture and the llm_calls log."""
from core.llm.base import *  # noqa: F401,F403
from core.llm.base import _card_numbers, _content_text  # noqa: F401
from core.llm.calls import LLM_CALLS_COLS, LLM_CALLS_DDL, CallLog, Escalate, PolicyResult, parse_json, run_policy  # noqa: F401
from core.llm.numcheck import number_check  # noqa: F401
from core.llm.tiers import Tier, est_cost, est_dbu, get_tier, load_llm_config  # noqa: F401
from core.llm.provenance import Untraced, check_provenance, normalize  # noqa: F401,E402
from core.llm.render import banned_hits, check_template, fill, parse_text_reply, placeholders  # noqa: F401,E402
from core.llm.checks import COMPARATIVES, banned_errors, check_all, comparison_errors, render_errors  # noqa: F401,E402
from core.llm.coverage import coverage_errors, rendered_fields, used_fields  # noqa: F401,E402

"""Model defaults shared by the agent, evaluations and release manifest."""

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"
DEFAULT_ANTHROPIC_FALLBACK_MODEL = "claude-haiku-5-5"

AUTH = dict(active=True, current_revision=True, automation_enabled=True, recipient_ok=True)
PORTFOLIO = ["LY1", "LY2", "PA1", "LI1", "NI1", "BO1", "MA1", "ST1", "TO1"]
# The scripted rehearsal uses its original restricted portfolio. Live discovery also covers these venues.
CATALOGUE_PORTFOLIO = [*PORTFOLIO, "LY3", "LY4", "PA2", "NI2"]

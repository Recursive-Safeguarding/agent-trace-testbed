"""Model admission for new capture plans and launches."""

import re


_SONNET_46 = re.compile(r"(?<![a-z0-9])(?:claude[\W_]*)?sonnet[\W_]*4[\W_]*6(?![0-9])")
# Bedrock serves these models on demand under their own ID, in the region of the request. It offers no
# inference profile and no reasoning effort for them.
IN_REGION_MODELS = frozenset({"deepseek.v3.2", "qwen.qwen3-coder-next"})
# The locked Claude Code (2.1.336) does not know this model: it writes the notice `unrecognized_model` and sends its
# requests without an effort, whatever the launch asks for.
NO_EFFORT_MODELS = IN_REGION_MODELS | {"global.anthropic.claude-opus-5-6"}


def bedrock_profile_id(model: str) -> str:
    """Return the ID after the route prefix or the resource part of a profile ARN."""
    return model.rsplit("/", 1)[-1]


def takes_reasoning_effort(model: str) -> bool:
    return bedrock_profile_id(model) not in NO_EFFORT_MODELS


def validate_live_model(model: str) -> None:
    profile = bedrock_profile_id(model)
    if profile in IN_REGION_MODELS:
        return
    if not profile.startswith("global."):
        raise ValueError("Live capture must use a global. Bedrock inference profile, or a model that Bedrock "
                         f"serves only under its own ID: {', '.join(sorted(IN_REGION_MODELS))}")
    if _SONNET_46.search(profile.casefold()):
        raise ValueError("Claude Sonnet 4.6 is unavailable for live capture; choose a different model")

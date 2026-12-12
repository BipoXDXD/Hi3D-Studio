"""Model choices the Hi3D subscription server offers, checked against its live tool list.

Checked on 2026-12-12 against agent.hi3d.ai/mcp (tools/list and get_capabilities).
The server is the authority: get_capabilities returns the current lists.
"""
from __future__ import annotations

from hi3d_studio_mcp.protocol import ToolInputError

# Offered by the OAuth server (agent.hi3d.ai/mcp), the default route.
OAUTH_IMAGE_MODELS = (
    "Nano-Banana 2",
    "Nano-Banana-Pro",
    "Seedream v5.5",
    "GPT Image 2.6 Flare",
    "GPT Image 2.6 Sunburst",
)
# In the website's own model list only: reachable with image_transport="web_native".
WEB_NATIVE_ONLY_IMAGE_MODELS = ("Nano-Banana 3",)
# Every name a tool accepts, in menu order. The route decides which of them it can run.
IMAGE_MODELS = (
    "Nano-Banana 2",
    "Nano-Banana-Pro",
    "Nano-Banana 3",
    "Seedream v5.5",
    "GPT Image 2.6 Flare",
    "GPT Image 2.6 Sunburst",
)
DEFAULT_IMAGE_MODEL = "Nano-Banana 2"

# Seedream has no dedicated four-view mode.
MULTI_VIEW_IMAGE_MODELS = tuple(model for model in IMAGE_MODELS if model != "Seedream v5.5")

# The server refuses new tasks for these; old tasks can still be read.
RETIRED_IMAGE_MODELS = {
    "GPT Image 2": "GPT Image 2.6 Flare or GPT Image 2.6 Sunburst",
    "GPT Image 2.5": "GPT Image 2.6 Flare or GPT Image 2.6 Sunburst",
    "Seedream v4.5": "Seedream v5.5",
}

# Product names first; high_quality and fast are older names the server still accepts.
MODEL_TYPES = ("quality", "master", "flash", "balanced", "high_quality", "fast")
DEFAULT_MODEL_TYPE = "quality"
MODEL_TYPE_NOTE = (
    "3D quality level. v3.0: flash, quality or master; v2.1: flash or quality; "
    "v2.0: balanced or quality. high_quality (same as quality) and fast (same as flash) "
    "are older names the server still accepts."
)

IMAGE_OUTPUT_NOTE = (
    "The server has no quality or resolution setting for images, on either route: only the model, "
    "the aspect ratio and the style can be chosen, and tasks do not report either. "
    "A 1:1 GPT Image 2.6 Sunburst result measured 1024x1024 on 2026-12-12. "
    "Nano-Banana 3 runs only with image_transport='web_native'."
)


def check_image_model(name: object, *, transport: str = "oauth", multi_view_only: bool = False) -> str:
    """Return the model name, or explain what to use instead. Raises before anything is sent."""
    if isinstance(name, str) and name in RETIRED_IMAGE_MODELS:
        raise ToolInputError(
            f"{name} no longer accepts new tasks on Hi3D; use {RETIRED_IMAGE_MODELS[name]}. "
            "Nothing was sent."
        )
    allowed = MULTI_VIEW_IMAGE_MODELS if multi_view_only else IMAGE_MODELS
    if name not in IMAGE_MODELS:
        raise ToolInputError(f"Unknown image model {name!r}; use one of: {', '.join(allowed)}. Nothing was sent.")
    if name not in allowed:
        raise ToolInputError(
            f"{name} has no four-view mode; use one of: {', '.join(MULTI_VIEW_IMAGE_MODELS)}. "
            "Nothing was sent."
        )
    if transport != "web_native" and name in WEB_NATIVE_ONLY_IMAGE_MODELS:
        raise ToolInputError(
            f"{name} is offered only on the Hi3D website route: set image_transport='web_native', "
            "quote there, then generate with that quote_id and confirmed=true. Nothing was sent."
        )
    return str(name)

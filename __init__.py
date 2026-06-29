bl_info = {
    "name": "AI Jewelry Assistant",
    "author": "Jewelry Designer",
    "version": (6, 3, 0),
    "blender": (3, 6, 0),
    "location": "View3D > Sidebar > AI Jewelry tab",
    "description": (
        "Unified AI jewelry design assistant. "
        "API mode: sends scene to OpenAI, Claude, Gemini, or NVIDIA. "
        "Offline mode: exports rich description files for external AI tools."
    ),
    "category": "3D View",
}

from . import scene_analyzer   # noqa: F401  (imported for side-effects on reload)
from . import api_client        # noqa: F401
from . import fallback_export   # noqa: F401
from . import ai_bridge


def register():
    ai_bridge.register()


def unregister():
    ai_bridge.unregister()


if __name__ == "__main__":
    register()

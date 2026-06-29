# AI Jewelry Agent Quick Reference

Current version: `6.3.0`

## Module Structure

```text
my_agent/
├── __init__.py          # Add-on metadata and register/unregister
├── ai_bridge.py         # UI, unified operator, script execution/history
├── api_client.py        # OpenAI/Claude/Gemini/NVIDIA API calls
├── scene_analyzer.py    # Direct scene analysis
└── fallback_export.py   # Offline report export
```

Removed from active add-on:

```text
agent_framework.py
generators.py
tool_registry.py
```

## Main Blender Operator

```python
import bpy

bpy.ops.ai.unified_agent(mode='build')
bpy.ops.ai.unified_agent(mode='analyze')
bpy.ops.ai.unified_agent(mode='improve')
bpy.ops.ai.unified_agent(mode='fix_code')
bpy.ops.ai.unified_agent(mode='report')
```

## UI Location

```text
View3D > Sidebar (N) > AI Jewelry > AI Jewelry Agent
```

Bottom composer:

```text
[ + ] [ prompt input ] [ model selector ] [ run ]
```

Plus menu actions:

```text
Analyze Current Scene
Improve Existing Jewelry
Fix Last Generated Script
View Generated Script
View Code Changes / Diff
Export Report
Open Settings & API
```

## Build Flow

```text
Prompt
  ↓
scene_analyzer.analyze_scene_fast()
  ↓
api_client.call_ai_agent(..., mode='build')
  ↓
API returns complete Blender Python in "script"
  ↓
ai_bridge._save_generated_script()
  ↓
ai_bridge.safe_exec(script)
  ↓
New objects are selected/framed
```

## API Function

```python
from my_agent import api_client

ok, response, err = api_client.call_ai_agent(
    api_key=api_key,
    prompt='create a simple necklace',
    context={'summary': 'scene summary'},
    mode='build',
    provider='NVIDIA',
    model='minimaxai/minimax-m3',
    timeout=120,
)
```

Expected build response:

```json
{
  "status": "ok",
  "message": "Created a simple necklace",
  "script": "import bpy\nimport math\n# full executable Blender Python",
  "change_summary": "Built chain links, pendant, and gold material"
}
```

## Script Rules

Generated scripts must:

- Be complete standalone Blender Python.
- Use `bpy`, `bmesh`, `math`, and/or `mathutils`.
- Create real objects directly.
- Convert mm to meters using `scale = 0.001`.
- Name created objects clearly.
- Create/assign materials directly.

Generated scripts must not:

- Import `my_agent`.
- Import `tool_registry`.
- Import `generators`.
- Return build plans.
- Use markdown code fences.

## Script Execution

```python
from my_agent import ai_bridge

ok, message = ai_bridge.safe_exec("""
import bpy
bpy.ops.mesh.primitive_cube_add(size=0.01)
bpy.context.object.name = 'Test_Jewel'
""")
```

Allowed imports inside generated code:

```python
import bpy
import bmesh
import math
import mathutils
```

## Scene Analysis

Fast AI context:

```python
from my_agent import scene_analyzer

analysis = scene_analyzer.analyze_scene_fast(selected_only=False)
summary = scene_analyzer.compact_summary_for_ai(analysis)
```

Full report data:

```python
data = scene_analyzer.analyze_scene(export_profile='AI_OPTIMIZED')
```

Changed-object helper:

```python
changes = scene_analyzer.analyze_changed_objects(depsgraph)
```

## Script Storage

Default folder:

```text
~/AI_Jewelry_Builder/generated_scripts/
```

Fallback folder:

```text
/tmp/AI_Jewelry_Builder/generated_scripts/
```

Important generated files/datablocks:

```text
jewelry_script_YYYY_MM_DD_HHMMSS.py
previous_script.py
improved_script.py
AI_Latest_Generated_Script
AI_Code_Changes_Diff
```

## Script Viewer Commands

```python
import bpy

bpy.ops.ai.open_latest_script()
bpy.ops.ai.open_code_diff()
bpy.ops.ai.save_latest_script()
```

Open a script from history:

```python
bpy.ops.ai.open_history_script(index=0)
```

These commands show the script in a visible Blender Text Editor. If no Text Editor is visible, the add-on converts a secondary area into one.

## Scene Properties

Most-used properties:

```python
scene = bpy.context.scene

scene.ai_build_prompt
scene.ai_agent_status
scene.ai_agent_error
scene.ai_build_last_result
scene.ai_latest_script_path
scene.ai_latest_script_name
scene.ai_last_change_summary
scene.ai_last_code_diff
scene.ai_last_response
scene.ai_scene_json
scene.ai_provider
scene.ai_model_choice
```

## Providers And Models

Scene provider:

```python
bpy.context.scene.ai_provider = 'NVIDIA'
```

Model selector values:

```text
AUTO
OPENAI_GPT4O
CLAUDE_SONNET
GEMINI_FLASH
NVIDIA_MINIMAX
```

Default model mapping:

```text
OPENAI  -> gpt-4o
CLAUDE  -> claude-3-5-sonnet-20240620
GEMINI  -> gemini-3.5-flash
NVIDIA  -> minimaxai/minimax-m3
```

## Preferences

API keys are stored in add-on preferences:

```text
OpenAI API Key
Claude API Key
Gemini API Key
NVIDIA API Key
Timeout
Export Directory
```

Environment variable fallbacks:

```text
OPENAI_API_KEY
ANTHROPIC_API_KEY
GEMINI_API_KEY
NVIDIA_API_KEY
```

## Offline Report

```python
bpy.ops.ai.unified_agent(mode='report')
```

Report generation uses:

```python
fallback_export.export_description_files(scene_data, output_dir, screenshot_b64=None)
```

## Error Recovery

If build script fails:

```python
bpy.ops.ai.unified_agent(mode='fix_code')
```

The fix action sends:

- Current scene summary
- Previous generated script
- Last Python error

The API should return a corrected complete script.

## Packaging Checklist

Include:

```text
__init__.py
ai_bridge.py
api_client.py
scene_analyzer.py
fallback_export.py
```

Exclude:

```text
generators.py
tool_registry.py
agent_framework.py
__pycache__/
old zip files
```

## Smoke Test

```bash
python -m py_compile __init__.py ai_bridge.py api_client.py scene_analyzer.py fallback_export.py
```

Blender registration test:

```bash
blender --background --python-expr "import sys; sys.path.insert(0, '/home/ubuntu/nav'); import my_agent; my_agent.register(); print(my_agent.bl_info['version']); my_agent.unregister()"
```

## Reinstall Note

If Blender still behaves like an older build after installing a new zip, restart Blender once. Blender can keep old `my_agent.*` modules in memory during repeated reinstall tests.


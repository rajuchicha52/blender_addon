# AI Jewelry Assistant Architecture

Current version: `6.3.0`  
Blender target: `3.6.x`

## Overview

The add-on is now a single AI Jewelry Agent that communicates with one API flow and executes complete Blender Python scripts returned by the AI.

The old multi-agent/build-plan architecture has been removed. There is no active `agent_framework.py`, `generators.py`, or `tool_registry.py` in the installable add-on.

## Current Design

The active add-on has one visible Blender sidebar panel:

```text
View3D Sidebar > AI Jewelry > AI Jewelry Agent
```

The panel contains:

- Agent status
- Generated code preview
- Code change summary/diff
- Recent generated scripts
- Bottom prompt composer
- `+` menu for advanced actions
- Model/provider selection

The agent supports internal modes through one operator:

```python
bpy.ops.ai.unified_agent(mode='build')
bpy.ops.ai.unified_agent(mode='analyze')
bpy.ops.ai.unified_agent(mode='improve')
bpy.ops.ai.unified_agent(mode='fix_code')
bpy.ops.ai.unified_agent(mode='report')
```

## Active Modules

```text
my_agent/
  __init__.py          Add-on metadata and register/unregister entry point
  ai_bridge.py         Blender UI, operators, script saving, script execution
  api_client.py        OpenAI/Claude/Gemini/NVIDIA API communication
  scene_analyzer.py    Direct Blender scene inspection and compact AI summaries
  fallback_export.py   Offline report/export fallback
```

Not part of the active installable add-on:

```text
agent_framework.py     Removed legacy multi-agent loop
generators.py          Removed procedural generator library
tool_registry.py       Removed build-plan executor
jewelry_ai_fast_addon.py Empty/unused local file
```

## Main Data Flow

```text
User prompt
  ↓
AI_OT_unified_agent(mode='build')
  ↓
scene_analyzer.analyze_scene_fast()
  ↓
api_client.call_ai_agent(prompt, context, mode='build')
  ↓
AI returns JSON containing a complete "script"
  ↓
ai_bridge._save_generated_script()
  ↓
ai_bridge.safe_exec(script)
  ↓
Scene is analyzed again and status/history are updated
```

## API Contract

All API actions go through:

```python
api_client.call_ai_agent(api_key, prompt, context, mode, model, provider, timeout)
```

Supported modes:

```text
build
analyze
improve
fix_code
report
```

For `build`, `improve`, and `fix_code`, the AI must return JSON like:

```json
{
  "status": "ok",
  "message": "short summary",
  "script": "import bpy\nimport math\n# complete executable Blender Python",
  "change_summary": "what changed and why"
}
```

Important API rules:

- Return complete standalone Blender Python.
- Do not return build plans.
- Do not return markdown code fences.
- Do not import `my_agent`, `tool_registry`, `generators`, or add-on helper modules.
- Create objects directly with `bpy`, `bmesh`, `math`, and `mathutils`.
- Convert millimeters to Blender meters with `scale = 0.001`.

## Script Execution

Generated code is executed by:

```python
ai_bridge.safe_exec(code)
```

Allowed imports:

```python
import bpy
import bmesh
import math
import mathutils
```

The sandbox also exposes:

```python
bpy, bmesh, math, mathutils, Vector
```

After execution, `AI_OT_unified_agent`:

- Detects newly created scene objects
- Selects and frames them where a 3D viewport is available
- Runs fast scene analysis
- Saves agent status and response data

## Script Storage

Generated scripts are saved to:

```text
~/AI_Jewelry_Builder/generated_scripts/
```

If Blender cannot write there, the add-on falls back to:

```text
/tmp/AI_Jewelry_Builder/generated_scripts/
```

Each script uses a timestamped filename:

```text
jewelry_script_YYYY_MM_DD_HHMMSS.py
```

The bridge also maintains:

```text
previous_script.py
improved_script.py
AI_Latest_Generated_Script      Blender Text datablock
AI_Code_Changes_Diff           Blender Text datablock
```

## Scene Analyzer

`scene_analyzer.py` is an internal tool, not a separate visible agent.

Fast path:

```python
scene_analyzer.analyze_scene_fast(selected_only=False)
scene_analyzer.compact_summary_for_ai(analysis)
```

Full/export path:

```python
scene_analyzer.analyze_scene(export_profile='AI_OPTIMIZED')
```

The analyzer is used to:

- Send current scene context to the API
- Count objects and mesh data
- Detect material issues
- Detect mesh issues
- Detect collisions/spacing issues
- Produce report/export data

## UI Architecture

Primary panel:

```python
AI_PT_unified_builder
```

Primary operator:

```python
AI_OT_unified_agent
```

Plus menu:

```python
AI_MT_agent_plus_menu
```

Script helpers:

```python
AI_OT_open_latest_script
AI_OT_save_latest_script
AI_OT_open_code_diff
AI_OT_open_history_script
```

The script-opening helpers create or reuse Blender Text datablocks and make a visible Text Editor available when needed.

## State Properties

Important `bpy.types.Scene` properties:

```python
ai_provider
ai_model_choice
ai_export_profile
ai_scene_json
ai_last_response
ai_last_export_path
ai_build_prompt
ai_build_last_result
ai_agent_status
ai_agent_error
ai_latest_script_path
ai_latest_script_name
ai_last_change_summary
ai_last_code_diff
ai_script_history
ai_script_history_index
```

## Error Handling

Missing API key:

- The operator cancels cleanly.
- The panel status shows `Error: No API key configured`.

API returns no script:

- The operator cancels.
- Status shows `AI did not return executable Blender Python`.

Generated code fails:

- The failed script is still saved.
- The Python error is stored in the status/change summary.
- The `Fix Last Generated Script` action can send the failed script and error back to the API.

Scene analysis fails:

- The error is shown in the single status area.

## Packaging

The installable zip should include only:

```text
my_agent/__init__.py
my_agent/ai_bridge.py
my_agent/api_client.py
my_agent/scene_analyzer.py
my_agent/fallback_export.py
```

Do not include:

```text
generators.py
tool_registry.py
agent_framework.py
__pycache__/
old zip builds
```

## Reinstall Note

Blender can keep stale `my_agent.*` modules in memory after repeated reinstall tests. If the UI behaves like an older version after installing a new zip, restart Blender once.


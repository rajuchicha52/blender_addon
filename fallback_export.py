"""fallback_export.py
Generates the 6-part human-readable and structured description files from scene data.
Writes to: <output_dir>/AI_Report/
"""

import os
import json
import math
from datetime import datetime


# ===================================================================
# HELPERS
# ===================================================================

def _deg(radians):
    return round(math.degrees(radians), 1)

def _sep(char='─', width=50):
    return char * width

def _heading(title):
    return f"\n{_sep()}\n  {title.upper()}\n{_sep()}\n"


# ===================================================================
# 01. SCENE SUMMARY
# ===================================================================

def _scene_summary(data):
    meta = data.get('metadata', {})
    an = data.get('analysis', {})
    
    mats = set()
    for o in data.get('objects', []):
        for m in o.get('materials', []):
            mats.add(m.get('name', 'Unknown'))
            
    lines = [
        "╔══════════════════════════════════════════════════╗",
        "║              SCENE SUMMARY                       ║",
        "╚══════════════════════════════════════════════════╝",
        "",
        f"Scene Name: {meta.get('scene_name', 'unnamed')}",
        "",
        f"Objects: {meta.get('object_count', 0)}",
        f"Mesh Objects: {an.get('mesh_object_count', 0)}",
        f"Lights: {an.get('light_count', 0)}",
        f"Camera: {'Present' if data.get('camera') else 'None'}",
        "",
        f"Materials: {', '.join(mats) if mats else 'None'}",
        "",
        f"Total Volume: {an.get('total_volume_mm3', 0)} mm³",
        f"Casting Ready: {'YES' if an.get('casting_ready') else 'NO'}",
        "",
    ]
    
    if data.get('heuristic_description'):
        lines.append("MODEL DESCRIPTION:")
        lines.append(data['heuristic_description'])
        lines.append("")
        
    issues = []
    colls = an.get('collisions', [])
    if colls: issues.append(f"• {len(colls)} collisions")
    
    spac = an.get('spacing_issues', [])
    if spac: issues.append(f"• {len(spac)} spacing issues")
    
    mesh_issues = an.get('total_mesh_issues', 0)
    if mesh_issues: issues.append(f"• {mesh_issues} mesh/manifold issues")
    
    lines.append("Detected Problems:")
    if issues:
        lines.extend(issues)
    else:
        lines.append("• None detected")
        
    return "\n".join(lines)


# ===================================================================
# 02. PROBLEM REPORT
# ===================================================================

def _problem_report(data):
    an = data.get('analysis', {})
    lines = [
        "╔══════════════════════════════════════════════════╗",
        "║             PROBLEM REPORT                       ║",
        "╚══════════════════════════════════════════════════╝",
        "",
        "Issues ranked by severity. AI should address CRITICAL and HIGH first.",
        ""
    ]
    
    all_issues = []
    
    for c in an.get('collisions', []):
        all_issues.append({
            'severity': c.get('severity', 'MEDIUM'),
            'type': 'Collision',
            'desc': f"{c['objects'][0]} ↔ {c['objects'][1]}",
            'detail': f"Distance: {c['centre_distance_mm']}mm overlap ({c['overlap_polygons']} polys)\nSuggested: {c.get('suggestion', 'Adjust locations.')}"
        })
        
    for s in an.get('spacing_issues', []):
        all_issues.append({
            'severity': s.get('severity', 'MEDIUM'),
            'type': 'Spacing',
            'desc': s['pair'],
            'detail': f"Actual: {s['actual_mm']}mm, Expected: {s['expected_mm']}mm (Deviation: {s['deviation_mm']}mm)"
        })
        
    for obj in data.get('objects', []):
        if obj.get('type') == 'MESH':
            m = obj.get('mesh', {})
            nm = m.get('non_manifold_edges', 0)
            za = m.get('zero_area_faces', 0)
            if nm > 0 or za > 0:
                all_issues.append({
                    'severity': 'HIGH' if nm > 10 else 'MEDIUM',
                    'type': 'Mesh Quality',
                    'desc': f"Issues on {obj['name']}",
                    'detail': f"Non-manifold edges: {nm}, Zero-area faces: {za}"
                })
                
    severity_order = {'CRITICAL': 0, 'HIGH': 1, 'MEDIUM': 2, 'LOW': 3}
    all_issues.sort(key=lambda x: severity_order.get(x['severity'], 99))
    
    if not all_issues:
        lines.append("No problems detected.")
    else:
        for issue in all_issues:
            lines.append(f"[{issue['severity']}] {issue['type']}")
            lines.append(f"{issue['desc']}")
            lines.append(f"{issue['detail']}")
            lines.append("")
            
    return "\n".join(lines)


# ===================================================================
# 03. MATERIAL REPORT
# ===================================================================

def _material_report(data):
    lines = [
        "╔══════════════════════════════════════════════════╗",
        "║              MATERIALS REPORT                    ║",
        "╚══════════════════════════════════════════════════╝",
        "",
    ]
    seen = {}
    for obj in data.get('objects', []):
        for mat in obj.get('materials', []):
            name = mat.get('name', '?')
            if name in seen:
                continue
            seen[name] = True
            lines.append(f"Material: {name}")
            for k, v in mat.items():
                if k != 'name':
                    lines.append(f"  {k:20}: {v}")
            
            metallic = mat.get('metallic', 0)
            roughness = mat.get('roughness', 0.5)
            transmission = mat.get('transmission', 0)
            if metallic >= 0.9:
                hint = "Gold / Silver / Metal"
            elif transmission >= 0.8:
                hint = "Glass / Gemstone (transmissive)"
            elif roughness <= 0.1:
                hint = "Polished surface"
            else:
                hint = "Diffuse / Matte"
            lines.append(f"  {'classification':20}: {hint}")
            lines.append("")
    return "\n".join(lines)


# ===================================================================
# 04. MESH REPORT
# ===================================================================

def _mesh_report(data):
    lines = [
        "╔══════════════════════════════════════════════════╗",
        "║               MESH REPORT                        ║",
        "╚══════════════════════════════════════════════════╝",
        "",
        "MANUFACTURING CHECK",
    ]
    
    an = data.get('analysis', {})
    lines.append(f"Casting Ready: {'YES' if an.get('casting_ready') else 'NO'}")
    lines.append("")
    
    lines.append("OBJECT RELATIONSHIPS")
    rels = data.get('relationships', {})
    if rels:
        for obj_name, r in rels.items():
            if r.get('parent') or r.get('children'):
                lines.append(f"{obj_name}:")
                if r.get('parent'): lines.append(f"  Parent: {r['parent']}")
                if r.get('children'): lines.append(f"  Children: {', '.join(r['children'])}")
    else:
        lines.append("No parent/child relationships.")
    lines.append("")
    
    lines.append("MESH DETAILS")
    for obj in data.get('objects', []):
        if obj.get('type') != 'MESH':
            continue
        m = obj.get('mesh', {})
        status = "✓ GOOD" if m.get('watertight') else "⚠ NEEDS REPAIR"
        lines += [
            f"▸ {obj['name']}  [{status}]",
            f"  Vertices    : {m.get('vertices', '?')}",
            f"  Faces       : {m.get('faces', '?')}",
            f"  Volume      : {m.get('volume_mm3', '?')} mm³",
            f"  Watertight  : {'YES' if m.get('watertight') else 'NO'}",
        ]
        dims = obj.get('dimensions_mm', [0, 0, 0])
        min_wall = min(d for d in dims if d > 0) if any(d > 0 for d in dims) else 0
        wall_ok = min_wall >= 0.8
        lines.append(f"  Thinnest dim: {round(min_wall, 2)} mm "
                      f"{'(casting OK)' if wall_ok else '(TOO THIN for casting ⚠)'}")
        lines.append("")
        
    return "\n".join(lines)


# ===================================================================
# 05. RENDER REPORT
# ===================================================================

def _render_report(data):
    lines = [
        "╔══════════════════════════════════════════════════╗",
        "║              RENDER REPORT                       ║",
        "╚══════════════════════════════════════════════════╝",
        "",
    ]
    
    cam = data.get('camera', {})
    lines.append(_heading("Camera"))
    if cam:
        loc = cam.get('location', [0, 0, 0])
        lines += [
            f"  Name      : {cam.get('name', '?')}",
            f"  Type      : {cam.get('type', '?')}",
            f"  Location  : X={loc[0]}  Y={loc[1]}  Z={loc[2]}",
        ]
    else:
        lines.append("  No camera in scene.")
        
    lines.append(_heading("Viewport Info"))
    lines.append("  Screenshot: viewport.png")
    lines.append(f"  Objects Visible: {len(data.get('objects', []))}")
        
    world = data.get('world', {})
    lines.append(_heading("World"))
    if world:
        lines.append(f"  Strength  : {world.get('strength', '?')}")
        if 'hdri' in world: lines.append(f"  HDRI      : {world['hdri']}")
    else:
        lines.append("  No world settings.")
        
    lights = data.get('lights', [])
    lines.append(_heading("Lights"))
    if lights:
        for lt in lights:
            lines.append(f"  [{lt.get('type', '?')}] {lt.get('name', '?')} ({lt.get('energy_w', '?')} W)")
    else:
        lines.append("  No lights.")

    return "\n".join(lines)


# ===================================================================
# 06. AI PROMPT
# ===================================================================

def _ai_prompt_report(data):
    return "\n".join([
        "╔══════════════════════════════════════════════════╗",
        "║                 AI PROMPT                        ║",
        "╚══════════════════════════════════════════════════╝",
        "",
        "You are a professional Blender jewelry engineer.",
        "",
        "Attached files:",
        "1. 01_scene_summary.txt",
        "2. 02_problem_report.txt",
        "3. 03_material_report.txt",
        "4. 04_mesh_report.txt",
        "5. 05_render_report.txt",
        "6. scene_data.json",
        "7. viewport.png",
        "",
        "Tasks:",
        "1. Read the summary and problem reports to understand the context.",
        "2. Identify root causes of all problems ranked as CRITICAL or HIGH.",
        "3. Explain the repair process for these issues.",
        "4. Output valid JSON containing the Python code fixes matching my required schema.",
        "5. Verify casting suitability.",
        "",
        "JSON SCHEMA REQUIREMENT:",
        "{",
        '  "summary": "...",',
        '  "issues": ["..."],',
        '  "fixes": [',
        '    {',
        '      "title": "...",',
        '      "explanation": "...",',
        '      "code": "..."',
        '    }',
        '  ]',
        "}",
        "",
        "The code must use only bpy, math, and mathutils.Vector."
    ])


# ===================================================================
# MAIN EXPORT FUNCTION
# ===================================================================

def export_description_files(scene_data, output_dir=None, screenshot_b64=None):
    if output_dir is None:
        output_dir = os.path.join(os.path.expanduser('~'), 'Desktop')

    report_dir = os.path.join(output_dir, 'AI_Report')
    os.makedirs(report_dir, exist_ok=True)

    if screenshot_b64:
        import base64
        try:
            with open(os.path.join(report_dir, 'viewport.png'), 'wb') as f:
                f.write(base64.b64decode(screenshot_b64))
        except Exception as e:
            print(f"Failed to save viewport screenshot: {e}")

    _write(os.path.join(report_dir, '01_scene_summary.txt'), _scene_summary(scene_data))
    _write(os.path.join(report_dir, '02_problem_report.txt'), _problem_report(scene_data))
    _write(os.path.join(report_dir, '03_material_report.txt'), _material_report(scene_data))
    _write(os.path.join(report_dir, '04_mesh_report.txt'), _mesh_report(scene_data))
    _write(os.path.join(report_dir, '05_render_report.txt'), _render_report(scene_data))
    _write(os.path.join(report_dir, '06_ai_prompt.txt'), _ai_prompt_report(scene_data))
    _write(os.path.join(report_dir, 'scene_data.json'), json.dumps(scene_data, indent=2))

    return report_dir


def _write(path, content):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(content)


# ===================================================================
# OFFLINE BUILD MODE — Build Request Descriptor  (07_build_prompt.txt)
# ===================================================================

_BUILD_TOOL_SCHEMA = """
AVAILABLE GENERATORS AND REQUIRED ARGS
=======================================

generate_ring
  inner_diameter_mm : float   (US size 5=15.7mm … size 13=22.2mm)
  band_width_mm     : float   (typical 2–8 mm)
  band_thickness_mm : float   (typical 1.5–3 mm)
  material_name     : string  ("gold" | "silver" | "rose_gold" | "platinum")

generate_cuban_chain
  length_mm      : float   (bracelet 180–220 mm, necklace 400–600 mm)
  link_width_mm  : float   (typical 4–14 mm)
  link_height_mm : float   (typical 3–8 mm)
  material_name  : string  ("gold" | "silver" | "rose_gold")

generate_curb_chain
  length_mm     : float   (same ranges as cuban)
  link_width_mm : float   (typical 3–10 mm)
  material_name : string  ("gold" | "silver" | "rose_gold")

generate_pendant
  width_mm      : float   (typical 8–30 mm)
  height_mm     : float   (typical 10–40 mm)
  thickness_mm  : float   (typical 1–4 mm)
  material_name : string  ("gold" | "silver" | "rose_gold" | "platinum")

generate_gemstone
  cut           : string  ("round" | "oval" | "cushion" | "princess")
  diameter_mm   : float   (typical 3–12 mm)
  depth_mm      : float   (typical 2–8 mm)
  material_name : string  ("diamond" | "ruby" | "emerald" | "sapphire" | "amethyst")

REQUIRED JSON OUTPUT FORMAT (output ONLY this, no markdown):
{
  "generator": "<generator name>",
  "args": { ... },
  "plan_summary": "One sentence describing what will be built."
}
"""


def export_build_request_file(build_prompt, output_dir=None):
    """
    Offline BUILD mode helper.

    Writes 07_build_prompt.txt inside <output_dir>/AI_Report/ — a fully
    formatted prompt the user can paste into any AI chat (ChatGPT, Claude,
    Gemini) to receive a valid build plan JSON.

    Args:
        build_prompt : str  — The user's natural-language build request.
        output_dir   : str or None — Where to write (default: ~/Desktop).

    Returns:
        str — Path to the folder containing 07_build_prompt.txt.
    """
    if output_dir is None:
        output_dir = os.path.join(os.path.expanduser('~'), 'Desktop')

    report_dir = os.path.join(output_dir, 'AI_Report')
    os.makedirs(report_dir, exist_ok=True)

    timestamp = datetime.utcnow().strftime('%Y-%m-%d %H:%M:%SZ')

    content_lines = [
        "╔══════════════════════════════════════════════════╗",
        "║            AI JEWELRY BUILD REQUEST              ║",
        "╚══════════════════════════════════════════════════╝",
        "",
        f"Generated : {timestamp}",
        "",
        "══════════════════════════════════════════════════",
        "  INSTRUCTIONS FOR AI ASSISTANT",
        "══════════════════════════════════════════════════",
        "",
        "You are an expert Blender jewelry CAD engineer working with a",
        "procedural generator library.",
        "",
        "The user wants to build this jewelry piece:",
        "",
        f"  \"{build_prompt}\"",
        "",
        "Your task:",
        "  1. Understand what jewelry piece is being requested.",
        "  2. Select the most appropriate generator from the list below.",
        "  3. Choose realistic, professionally correct dimensions.",
        "  4. Output ONLY valid JSON in the schema shown below.",
        "  5. Do NOT include markdown, explanation, or extra text.",
        "",
        _BUILD_TOOL_SCHEMA,
        "══════════════════════════════════════════════════",
        "  HOW TO USE THE RESULT",
        "══════════════════════════════════════════════════",
        "",
        "1. Copy the JSON the AI returns.",
        "2. In Blender, switch AI Jewelry Assistant → BUILD mode.",
        "3. Paste the JSON into the 'Build Plan JSON' field.",
        "4. Click 'Execute Build Plan'.",
        "",
        "Or: enter your build prompt directly in BUILD mode and use",
        "the API path (requires an API key) to get the plan automatically.",
    ]

    _write(
        os.path.join(report_dir, '07_build_prompt.txt'),
        '\n'.join(content_lines),
    )

    return report_dir

"""ai_bridge.py
Orchestration layer: operators, panel, preferences, registration.
All heavy logic lives in scene_analyzer, api_client, fallback_export.
"""

import bpy
import os
import json
import tempfile
import difflib
from datetime import datetime
import bmesh
import mathutils
from mathutils import Vector
import math

from . import scene_analyzer
from . import api_client
from . import fallback_export


# ===================================================================
# SAFE CODE EXECUTION
# ===================================================================

def safe_exec(code):
    """Execute AI-generated code in a restricted namespace."""
    def safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        allowed = {'bpy', 'bmesh', 'math', 'mathutils'}
        root_name = name.split('.', 1)[0]
        if root_name not in allowed:
            raise ImportError(f'Import not allowed: {name}')
        return __import__(name, globals, locals, fromlist, level)

    safe_builtins = {
        '__import__': safe_import,
        'len': len,
        'range': range,
        'list': list,
        'dict': dict,
        'set': set,
        'tuple': tuple,
        'int': int,
        'float': float,
        'str': str,
        'bool': bool,
        'print': print,
        'abs': abs,
        'min': min,
        'max': max,
        'round': round,
        'enumerate': enumerate,
        'zip': zip,
        'isinstance': isinstance,
        'hasattr': hasattr,
        'getattr': getattr,
        'setattr': setattr,
        'sorted': sorted,
        'reversed': reversed,
        'sum': sum,
        'any': any,
        'all': all,
        'object': object,
        'Exception': Exception,
        'ValueError': ValueError,
        'TypeError': TypeError,
    }
    ns = {
        '__builtins__': safe_builtins,
        '__name__': '__main__',
        'bpy': bpy,
        'bmesh': bmesh,
        'math': math,
        'mathutils': mathutils,
        'Vector': Vector,
    }
    try:
        exec(code, ns)
        return True, 'Executed successfully'
    except Exception as e:
        return False, str(e)


def _is_default_cube(obj):
    if obj.name != 'Cube' or obj.type != 'MESH':
        return False
    if len(obj.data.vertices) != 8 or len(obj.data.polygons) != 6:
        return False
    return (
        abs(obj.location.x) < 1e-6 and
        abs(obj.location.y) < 1e-6 and
        abs(obj.location.z) < 1e-6 and
        all(abs(v - 1.0) < 1e-6 for v in obj.scale)
    )


def _should_remove_default_cube(scene):
    mesh_objs = [obj for obj in scene.objects if obj.type == 'MESH']
    return len(mesh_objs) == 1 and _is_default_cube(mesh_objs[0])


def _prepare_scene_for_build(context):
    """
    Remove Blender's untouched startup cube before first procedural build.

    This prevents real-scale jewelry at the origin from being hidden inside the
    default 2 m cube. User-created scenes are left alone.
    """
    scene = context.scene
    if not _should_remove_default_cube(scene):
        return []

    removed = []
    for obj in list(scene.objects):
        if _is_default_cube(obj):
            removed.append(obj.name)
            bpy.data.objects.remove(obj, do_unlink=True)
    return removed


def _focus_created_objects(context, objects):
    """Select generated objects, set the active object, and frame them if a viewport exists."""
    objects = [obj for obj in objects if obj and obj.name in bpy.data.objects]
    if not objects:
        return

    for obj in context.scene.objects:
        obj.select_set(False)

    for obj in objects:
        obj.select_set(True)

    context.view_layer.objects.active = objects[0]

    if not context.screen:
        return

    for area in context.screen.areas:
        if area.type != 'VIEW_3D':
            continue
        region = next((r for r in area.regions if r.type == 'WINDOW'), None)
        space = next((s for s in area.spaces if s.type == 'VIEW_3D'), None)
        if not region or not space:
            continue
        with context.temp_override(area=area, region=region, space_data=space):
            bpy.ops.view3d.view_selected(use_all_regions=False)
        break


def _script_dir():
    folder = os.path.expanduser('~/AI_Jewelry_Builder/generated_scripts')
    try:
        os.makedirs(folder, exist_ok=True)
        probe = os.path.join(folder, '.write_test')
        with open(probe, 'w', encoding='utf-8') as handle:
            handle.write('')
        os.remove(probe)
        return folder
    except OSError:
        fallback = os.path.join(tempfile.gettempdir(), 'AI_Jewelry_Builder', 'generated_scripts')
        os.makedirs(fallback, exist_ok=True)
        return fallback


def _timestamp():
    return datetime.now().strftime('%Y_%m_%d_%H%M%S')


def _latest_script_text(context):
    path = getattr(context.scene, 'ai_latest_script_path', '')
    if path and os.path.exists(path):
        with open(path, 'r', encoding='utf-8') as handle:
            return handle.read()
    return ''


def _simple_diff(old_text, new_text):
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    diff = difflib.unified_diff(
        old_lines,
        new_lines,
        fromfile='previous_script.py',
        tofile='improved_script.py',
        lineterm='',
    )
    return '\n'.join(diff)


def _save_generated_script(context, script, summary='', source='agent'):
    folder = _script_dir()
    previous_text = _latest_script_text(context)
    filename = f'jewelry_script_{_timestamp()}.py'
    filepath = os.path.join(folder, filename)
    counter = 1
    while os.path.exists(filepath):
        filename = f'jewelry_script_{_timestamp()}_{counter:02d}.py'
        filepath = os.path.join(folder, filename)
        counter += 1

    with open(filepath, 'w', encoding='utf-8') as handle:
        handle.write(script or '')

    diff_text = _simple_diff(previous_text, script or '') if previous_text else ''

    if previous_text:
        with open(os.path.join(folder, 'previous_script.py'), 'w', encoding='utf-8') as handle:
            handle.write(previous_text)
    with open(os.path.join(folder, 'improved_script.py'), 'w', encoding='utf-8') as handle:
        handle.write(script or '')

    context.scene.ai_latest_script_path = filepath
    context.scene.ai_latest_script_name = filename
    context.scene.ai_last_code_diff = diff_text
    context.scene.ai_last_change_summary = summary or f'Script saved from {source}.'

    text = bpy.data.texts.get('AI_Latest_Generated_Script') or bpy.data.texts.new('AI_Latest_Generated_Script')
    text.clear()
    text.write(script or '')

    item = context.scene.ai_script_history.add()
    item.filename = filename
    item.filepath = filepath
    item.summary = context.scene.ai_last_change_summary
    item.diff = diff_text
    item.timestamp = datetime.now().isoformat(timespec='seconds')
    return filepath


def _open_latest_script_text(context):
    script = _latest_script_text(context)
    if not script:
        return False
    _show_text_block(context, 'AI_Latest_Generated_Script', script)
    return True


def _show_text_block(context, name, content=None):
    text = bpy.data.texts.get(name) or bpy.data.texts.new(name)
    if content is not None:
        text.clear()
        text.write(content)

    def assign_to_screen(screen):
        if not screen:
            return False
        for area in screen.areas:
            if area.type != 'TEXT_EDITOR':
                continue
            for space in area.spaces:
                if space.type == 'TEXT_EDITOR':
                    space.text = text
                    return True
        return False

    def assign_later():
        assign_to_screen(bpy.context.screen)
        return None

    if assign_to_screen(context.screen):
        bpy.app.timers.register(assign_later, first_interval=0.1)
        return text

    scripting = bpy.data.workspaces.get('Scripting')
    if scripting and context.window:
        context.window.workspace = scripting
        if assign_to_screen(context.window.screen) and any(area.type == 'TEXT_EDITOR' for area in context.window.screen.areas):
            bpy.app.timers.register(assign_later, first_interval=0.1)
            return text
        if scripting.screens:
            assign_to_screen(scripting.screens[0])

    target_area = context.area
    if not target_area and context.screen:
        preferred = {'DOPESHEET_EDITOR', 'INFO', 'CONSOLE'}
        target_area = next((area for area in context.screen.areas if area.type in preferred), None)
        if not target_area:
            target_area = max(context.screen.areas, key=lambda area: area.width * area.height, default=None)

    if target_area:
        target_area.type = 'TEXT_EDITOR'
        for space in target_area.spaces:
            if space.type == 'TEXT_EDITOR':
                space.text = text
                break
    bpy.app.timers.register(assign_later, first_interval=0.1)
    return text


def _status(context, value, detail=''):
    context.scene.ai_agent_status = value
    context.scene.ai_agent_error = detail if value.startswith('Error') else ''
    context.scene.ai_build_last_result = value if not detail else f'{value}: {detail}'


def _scene_context():
    fast = scene_analyzer.analyze_scene_fast(selected_only=False)
    return {
        'summary': scene_analyzer.compact_summary_for_ai(fast),
        'analysis': fast,
    }


def _prefs(context):
    entry = context.preferences.addons.get(__package__)
    return entry.preferences if entry else None


def get_api_key(context, provider):
    prefs = _prefs(context)
    if provider == 'OPENAI':
        if prefs and prefs.openai_api_key: return prefs.openai_api_key
        return os.getenv('OPENAI_API_KEY')
    elif provider == 'CLAUDE':
        if prefs and prefs.claude_api_key: return prefs.claude_api_key
        return os.getenv('ANTHROPIC_API_KEY')
    elif provider == 'GEMINI':
        if prefs and prefs.gemini_api_key: return prefs.gemini_api_key
        return os.getenv('GEMINI_API_KEY')
    elif provider == 'NVIDIA':
        if prefs and prefs.nvidia_api_key: return prefs.nvidia_api_key
        return os.getenv('NVIDIA_API_KEY')
    return ''


def get_model_for_provider(provider):
    models = {
        'OPENAI': 'gpt-4o',
        'CLAUDE': 'claude-3-5-sonnet-20240620',
        'GEMINI': 'gemini-3.5-flash',
        'NVIDIA': 'minimaxai/minimax-m3',
    }
    return models.get(provider, models['OPENAI'])


def get_provider_and_model(scene):
    selected = getattr(scene, 'ai_model_choice', 'AUTO')
    choices = {
        'OPENAI_GPT4O': ('OPENAI', 'gpt-4o'),
        'CLAUDE_SONNET': ('CLAUDE', 'claude-3-5-sonnet-20240620'),
        'GEMINI_FLASH': ('GEMINI', 'gemini-3.5-flash'),
        'NVIDIA_MINIMAX': ('NVIDIA', 'minimaxai/minimax-m3'),
    }
    if selected in choices:
        return choices[selected]
    return scene.ai_provider, get_model_for_provider(scene.ai_provider)


def get_timeout_for_provider(context, provider):
    base = _prefs(context).timeout if _prefs(context) else 30
    if provider == 'NVIDIA':
        return max(base, 120)
    return base


def _draw_text_preview(layout, text, empty='Nothing to show yet', max_lines=12, max_chars=110):
    if not text:
        layout.label(text=empty)
        return
    for line in text.splitlines()[:max_lines]:
        layout.label(text=line[:max_chars])


# ===================================================================
# UNIFIED AGENT OPERATORS AND PANELS
# ===================================================================

class AIScriptHistoryItem(bpy.types.PropertyGroup):
    filename: bpy.props.StringProperty(name='Filename')
    filepath: bpy.props.StringProperty(name='Filepath')
    summary: bpy.props.StringProperty(name='Summary')
    diff: bpy.props.StringProperty(name='Diff')
    timestamp: bpy.props.StringProperty(name='Timestamp')


class AI_OT_unified_agent(bpy.types.Operator):
    bl_idname = 'ai.unified_agent'
    bl_label = 'Run AI Jewelry Agent'
    bl_description = 'Run the unified AI jewelry agent'

    mode: bpy.props.EnumProperty(
        name='Agent Mode',
        items=[
            ('build', 'Build From Prompt', ''),
            ('analyze', 'Analyze Current Scene', ''),
            ('improve', 'Improve Existing Jewelry', ''),
            ('fix_code', 'Fix Last Generated Script', ''),
            ('report', 'Export Report', ''),
        ],
        default='build',
    )

    def execute(self, context):
        try:
            return self._execute(context)
        except Exception as exc:
            _status(context, 'Error', str(exc))
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

    def _execute(self, context):
        scene = context.scene
        mode = self.mode
        prompt = scene.ai_build_prompt.strip()

        if mode == 'build' and not prompt:
            _status(context, 'Error', 'Enter a prompt first')
            self.report({'WARNING'}, 'Enter a prompt first')
            return {'CANCELLED'}

        if mode == 'report':
            return self._export_report(context)

        if mode == 'analyze':
            return self._analyze_scene(context)

        provider, model = get_provider_and_model(scene)
        api_key = get_api_key(context, provider)
        if not api_key:
            _status(context, 'Error', f'No API key configured for {provider}')
            self.report({'WARNING'}, f'No API key configured for {provider}')
            return {'CANCELLED'}

        timeout = get_timeout_for_provider(context, provider)

        if mode == 'build':
            _status(context, 'Generating script')
            _prepare_scene_for_build(context)
            context_data = _scene_context()
            ok, response, err = api_client.call_ai_agent(
                api_key, prompt, context_data, 'build',
                provider=provider, model=model, timeout=timeout,
            )
            if not ok:
                _status(context, 'Error', err)
                self.report({'ERROR'}, err)
                return {'CANCELLED'}
            script = response.get('script', '')
            if not script:
                _status(context, 'Error', 'AI did not return executable Blender Python')
                return {'CANCELLED'}
            return self._save_and_run_script(context, script, response.get('change_summary', response.get('message', 'Build generated')))

        if mode in ('improve', 'fix_code'):
            _status(context, 'Improving model' if mode == 'improve' else 'Fixing last script')
            context_data = _scene_context()
            context_data['previous_script'] = _latest_script_text(context)
            context_data['last_error'] = scene.ai_agent_error
            ok, response, err = api_client.call_ai_agent(
                api_key, prompt or mode, context_data, mode,
                provider=provider, model=model, timeout=timeout,
            )
            if not ok:
                _status(context, 'Error', err)
                self.report({'ERROR'}, err)
                return {'CANCELLED'}
            script = response.get('script', '')
            if not script:
                _status(context, 'Error', 'AI did not return executable Python code')
                return {'CANCELLED'}
            return self._save_and_run_script(context, script, response.get('change_summary', response.get('message', '')))

        return {'FINISHED'}

    def _save_and_run_script(self, context, script, summary):
        path = _save_generated_script(context, script, summary, source=self.mode)
        _status(context, 'Running script')
        before_names = {obj.name for obj in context.scene.objects}
        ok, msg = safe_exec(script)
        if not ok:
            _status(context, 'Error', msg)
            context.scene.ai_last_change_summary = f'Failed script saved: {path}\nError: {msg}'
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}
        created = [obj for obj in context.scene.objects if obj.name not in before_names]
        _focus_created_objects(context, created)
        _status(context, 'Analyzing scene')
        context.scene.ai_last_response = json.dumps(_scene_context().get('analysis', {}), indent=2)
        detail = summary or f'Script executed; created {len(created)} object(s)'
        _status(context, 'Idle', detail)
        self.report({'INFO'}, 'Script executed')
        return {'FINISHED'}

    def _analyze_scene(self, context):
        _status(context, 'Analyzing scene')
        try:
            fast = scene_analyzer.analyze_scene_fast(selected_only=False)
            context.scene.ai_last_response = json.dumps(fast, indent=2)
            context.scene.ai_scene_json = json.dumps(scene_analyzer.analyze_scene(export_profile=context.scene.ai_export_profile), indent=2)
            _status(context, 'Idle', fast.get('summary', 'Scene analyzed'))
            self.report({'INFO'}, fast.get('summary', 'Scene analyzed'))
            return {'FINISHED'}
        except Exception as exc:
            _status(context, 'Error', f'Scene analysis failed: {exc}')
            return {'CANCELLED'}

    def _export_report(self, context):
        _status(context, 'Exporting report')
        data = scene_analyzer.analyze_scene(export_profile=context.scene.ai_export_profile)
        context.scene.ai_scene_json = json.dumps(data, indent=2)
        prefs = _prefs(context)
        out_dir = prefs.export_dir if prefs and prefs.export_dir else None
        folder = fallback_export.export_description_files(data, out_dir, None)
        context.scene.ai_last_export_path = folder
        _status(context, 'Idle', f'Report exported: {folder}')
        self.report({'INFO'}, f'Report exported: {folder}')
        return {'FINISHED'}

class AI_OT_open_settings(bpy.types.Operator):
    bl_idname = 'ai.open_settings'
    bl_label = 'Open Settings & API'

    def execute(self, context):
        bpy.ops.screen.userpref_show()
        return {'FINISHED'}


class AI_OT_open_latest_script(bpy.types.Operator):
    bl_idname = 'ai.open_latest_script'
    bl_label = 'Open in Text Editor'

    def execute(self, context):
        if not _open_latest_script_text(context):
            self.report({'WARNING'}, 'No generated script yet')
            return {'CANCELLED'}
        self.report({'INFO'}, 'Loaded latest script into Blender Text Editor')
        return {'FINISHED'}


class AI_OT_save_latest_script(bpy.types.Operator):
    bl_idname = 'ai.save_latest_script'
    bl_label = 'Save Script'

    def execute(self, context):
        path = context.scene.ai_latest_script_path
        if not path or not os.path.exists(path):
            self.report({'WARNING'}, 'No generated script to save')
            return {'CANCELLED'}
        self.report({'INFO'}, f'Script saved: {path}')
        return {'FINISHED'}


class AI_OT_open_code_diff(bpy.types.Operator):
    bl_idname = 'ai.open_code_diff'
    bl_label = 'View Code Changes / Diff'

    def execute(self, context):
        diff_text = context.scene.ai_last_code_diff
        summary = context.scene.ai_last_change_summary
        if not diff_text and not summary:
            self.report({'WARNING'}, 'No code changes recorded yet')
            return {'CANCELLED'}

        parts = []
        if summary:
            parts.append('Change Summary:\n' + summary)
        if diff_text:
            parts.append(diff_text)
        else:
            parts.append('No diff available for the first generated script.')
        _show_text_block(context, 'AI_Code_Changes_Diff', '\n\n'.join(parts))
        self.report({'INFO'}, 'Loaded code changes into Blender Text Editor')
        return {'FINISHED'}


class AI_OT_open_history_script(bpy.types.Operator):
    bl_idname = 'ai.open_history_script'
    bl_label = 'Open Previous Script'

    index: bpy.props.IntProperty(default=0)

    def execute(self, context):
        if self.index < 0 or self.index >= len(context.scene.ai_script_history):
            return {'CANCELLED'}
        item = context.scene.ai_script_history[self.index]
        if not os.path.exists(item.filepath):
            self.report({'WARNING'}, 'Script file no longer exists')
            return {'CANCELLED'}
        with open(item.filepath, 'r', encoding='utf-8') as handle:
            script = handle.read()
        _show_text_block(context, item.filename, script)
        context.scene.ai_script_history_index = self.index
        return {'FINISHED'}


class AI_MT_agent_plus_menu(bpy.types.Menu):
    bl_label = 'AI Jewelry Agent Actions'
    bl_idname = 'AI_MT_agent_plus_menu'

    def draw(self, context):
        layout = self.layout
        layout.operator('ai.unified_agent', text='Analyze Current Scene', icon='VIEWZOOM').mode = 'analyze'
        layout.operator('ai.unified_agent', text='Improve Existing Jewelry', icon='MODIFIER').mode = 'improve'
        layout.operator('ai.unified_agent', text='Fix Last Generated Script', icon='SCRIPT').mode = 'fix_code'
        layout.operator('ai.open_latest_script', text='View Generated Script', icon='TEXT')
        layout.operator('ai.open_code_diff', text='View Code Changes / Diff', icon='FILE_TEXT')
        layout.operator('ai.unified_agent', text='Export Report', icon='EXPORT').mode = 'report'
        layout.separator()
        layout.prop(context.scene, 'ai_provider', text='Provider')
        layout.prop(context.scene, 'ai_export_profile', text='Export Profile')
        layout.separator()
        layout.operator('ai.open_settings', text='Open Settings & API', icon='PREFERENCES')


class AI_PT_unified_builder(bpy.types.Panel):
    bl_label = 'AI Jewelry Agent'
    bl_idname = 'AI_PT_unified_builder'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'AI Jewelry'

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        box = layout.box()
        row = box.row(align=True)
        row.label(text='Agent', icon='AUTO')
        row.label(text=scene.ai_agent_status or 'Idle')
        if scene.ai_agent_error:
            box.label(text=scene.ai_agent_error, icon='ERROR')
        if scene.ai_build_last_result:
            _draw_text_preview(box, scene.ai_build_last_result, max_lines=4)

        box = layout.box()
        row = box.row(align=True)
        row.label(text='Generated Code', icon='TEXT')
        row.label(text=scene.ai_latest_script_name or '')
        row = box.row(align=True)
        row.operator('ai.open_latest_script', icon='TEXT', text='Open')
        row.operator('ai.save_latest_script', icon='FILE_TICK', text='Save')
        script = _latest_script_text(context)
        _draw_text_preview(box, script, empty='Generated Python will appear here', max_lines=14, max_chars=96)

        box = layout.box()
        row = box.row(align=True)
        row.label(text='Code Changes', icon='FILE_TEXT')
        row.operator('ai.open_code_diff', icon='TEXT', text='')
        if scene.ai_last_change_summary:
            _draw_text_preview(box, scene.ai_last_change_summary, max_lines=5, max_chars=96)
        _draw_text_preview(box, scene.ai_last_code_diff, empty='No diff yet', max_lines=8, max_chars=96)

        box = layout.box()
        box.label(text='Recent Scripts', icon='TIME')
        if scene.ai_script_history:
            for idx, item in enumerate(reversed(scene.ai_script_history)):
                real_index = len(scene.ai_script_history) - idx - 1
                row = box.row(align=True)
                row.label(text=item.filename)
                op = row.operator('ai.open_history_script', text='', icon='TEXT')
                op.index = real_index
                if idx >= 3:
                    break
        else:
            box.label(text='No script history yet')

        layout.separator()
        composer = layout.box()
        composer.label(text='What would you like to create?')
        composer.prop(scene, 'ai_build_prompt', text='')
        row = composer.row(align=True)
        row.menu('AI_MT_agent_plus_menu', text='', icon='ADD')
        row.prop(scene, 'ai_model_choice', text='')
        row.operator('ai.unified_agent', icon='PLAY', text='').mode = 'build'


class AI_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    openai_api_key: bpy.props.StringProperty(
        name='OpenAI API Key',
        default='',
        subtype='PASSWORD',
        description='Optional. If blank, will look for OPENAI_API_KEY env var',
    )
    claude_api_key: bpy.props.StringProperty(
        name='Claude API Key',
        default='',
        subtype='PASSWORD',
        description='Optional. If blank, will look for ANTHROPIC_API_KEY env var',
    )
    gemini_api_key: bpy.props.StringProperty(
        name='Gemini API Key',
        default='',
        subtype='PASSWORD',
        description='Optional. If blank, will look for GEMINI_API_KEY env var',
    )
    nvidia_api_key: bpy.props.StringProperty(
        name='NVIDIA API Key',
        default='',
        subtype='PASSWORD',
        description='Optional. If blank, will look for NVIDIA_API_KEY env var',
    )
    timeout: bpy.props.IntProperty(
        name='Timeout (s)',
        default=30,
        min=5, max=300,
    )
    export_dir: bpy.props.StringProperty(
        name='Export Directory',
        default='',
        subtype='DIR_PATH',
        description='Where to save AI_Report folder. Leave blank for ~/Desktop',
    )

    def draw(self, context):
        layout = self.layout
        
        box = layout.box()
        box.label(text='API Key Configuration')
        box.prop(self, 'openai_api_key')
        box.prop(self, 'claude_api_key')
        box.prop(self, 'gemini_api_key')
        box.prop(self, 'nvidia_api_key')
        box.prop(self, 'timeout')

        box2 = layout.box()
        box2.label(text='File Export Settings')
        box2.prop(self, 'export_dir', text='Export Directory')
        if not self.export_dir:
            box2.label(text='Default: ~/Desktop/AI_Report/', icon='INFO')


# ===================================================================
# REGISTRATION
# ===================================================================

classes = [
    AIScriptHistoryItem,
    AI_AddonPreferences,
    AI_OT_unified_agent,
    AI_OT_open_settings,
    AI_OT_open_latest_script,
    AI_OT_save_latest_script,
    AI_OT_open_code_diff,
    AI_OT_open_history_script,
    AI_MT_agent_plus_menu,
    AI_PT_unified_builder,
]

_SCENE_PROPS = {
    'ai_provider': lambda: bpy.props.EnumProperty(
        name='API Provider',
        items=[
            ('OPENAI', 'OpenAI', ''),
            ('CLAUDE', 'Claude', ''),
            ('GEMINI', 'Gemini', ''),
            ('NVIDIA', 'NVIDIA MiniMax-M3', ''),
        ],
        default='OPENAI',
    ),
    'ai_model_choice': lambda: bpy.props.EnumProperty(
        name='Model',
        items=[
            ('AUTO', 'Auto', 'Use the selected provider default model'),
            ('OPENAI_GPT4O', 'GPT-4o', 'OpenAI GPT-4o'),
            ('CLAUDE_SONNET', 'Claude', 'Claude 3.5 Sonnet'),
            ('GEMINI_FLASH', 'Gemini', 'Gemini Flash'),
            ('NVIDIA_MINIMAX', 'MiniMax', 'NVIDIA MiniMax-M3'),
        ],
        default='AUTO',
    ),
    'ai_export_profile': lambda: bpy.props.EnumProperty(
        name='Export Profile',
        items=[
            ('AI_OPTIMIZED', 'AI Optimized', 'Lean data for AI consumption (saves tokens)'),
            ('DETAILED',     'Detailed',     'Include exhaustive vertex samples and full telemetry'),
            ('MANUFACTURING','Manufacturing','Focus heavily on casting checks and geometry'),
        ],
        default='AI_OPTIMIZED',
    ),
    'ai_scene_json':          lambda: bpy.props.StringProperty(default=''),
    'ai_last_response':       lambda: bpy.props.StringProperty(default=''),
    'ai_last_export_path':    lambda: bpy.props.StringProperty(default=''),
    # ── BUILD mode props ──────────────────────────────────────────
    'ai_build_prompt': lambda: bpy.props.StringProperty(
        name='Build Prompt',
        description='Describe the jewelry piece you want to create in natural language',
        default='',
        maxlen=512,
    ),
    'ai_build_last_result': lambda: bpy.props.StringProperty(default=''),
    # ── AGENT mode props ──────────────────────────────────────────
    'ai_agent_status':      lambda: bpy.props.StringProperty(default='Idle'),
    'ai_agent_error':       lambda: bpy.props.StringProperty(default=''),
    'ai_latest_script_path': lambda: bpy.props.StringProperty(default=''),
    'ai_latest_script_name': lambda: bpy.props.StringProperty(default=''),
    'ai_last_change_summary': lambda: bpy.props.StringProperty(default='', maxlen=4096),
    'ai_last_code_diff': lambda: bpy.props.StringProperty(default='', maxlen=12000),
    'ai_script_history': lambda: bpy.props.CollectionProperty(type=AIScriptHistoryItem),
    'ai_script_history_index': lambda: bpy.props.IntProperty(default=0),
}


def register():
    # 1. Register all classes before assigning Scene collection properties.
    for c in classes:
        bpy.utils.register_class(c)

    # 2. Now it is safe to attach Scene properties.
    for name, factory in _SCENE_PROPS.items():
        if not hasattr(bpy.types.Scene, name):   # guard against double-registration on reload
            setattr(bpy.types.Scene, name, factory())


def unregister():
    # 1. Remove Scene properties first.
    for name in _SCENE_PROPS:
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)

    # 2. Unregister classes in reverse order.
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

"""scene_analyzer.py
Analyzes the Blender scene and returns a structured data dict.
No UI, no operators — pure data extraction.
"""

import bpy
import bmesh
import math
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from datetime import datetime


# ===================================================================
# VOLUME
# ===================================================================

def get_true_volume(obj):
    """Mesh volume in mm³ using evaluated (modifier-applied) mesh."""
    if obj.type != 'MESH':
        return 0.0
    try:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        eval_mesh = eval_obj.to_mesh()
        bm = bmesh.new()
        bm.from_mesh(eval_mesh)
        bm.faces.ensure_lookup_table()
        vol = bm.calc_volume(signed=False)
        bm.free()
        eval_obj.to_mesh_clear()
        return vol * 1e9
    except Exception:
        return 0.0


# ===================================================================
# NON-MANIFOLD + MESH QUALITY
# ===================================================================

def get_mesh_quality(obj):
    """Return non-manifold edges, zero-area faces, and thin faces."""
    if obj.type != 'MESH':
        return {'non_manifold_edges': [], 'zero_area_faces': 0, 'watertight': True}

    bm = bmesh.new()
    bm.from_mesh(obj.data)

    nm_edges = []
    for e in bm.edges:
        if not e.is_manifold:
            v1 = obj.matrix_world @ e.verts[0].co
            v2 = obj.matrix_world @ e.verts[1].co
            nm_edges.append({
                'v1': [round(v1.x, 4), round(v1.y, 4), round(v1.z, 4)],
                'v2': [round(v2.x, 4), round(v2.y, 4), round(v2.z, 4)],
                'length_mm': round((v2 - v1).length * 1000, 3),
            })

    zero_area = sum(1 for f in bm.faces if f.calc_area() < 1e-8)
    bm.free()

    return {
        'non_manifold_edges': nm_edges,
        'zero_area_faces': zero_area,
        'watertight': len(nm_edges) == 0 and zero_area == 0,
    }


# ===================================================================
# VERTEX SAMPLING
# ===================================================================

def sample_vertices(obj, max_count=12):
    """Sample world-space vertex positions from the evaluated mesh."""
    if obj.type != 'MESH':
        return []
    try:
        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = obj.evaluated_get(depsgraph)
        eval_mesh = eval_obj.to_mesh()
        verts = eval_mesh.vertices
        total = len(verts)
        if total == 0:
            eval_obj.to_mesh_clear()
            return []
        step = max(1, total // max_count)
        samples = []
        for i in range(0, total, step)[:max_count]:
            w = obj.matrix_world @ verts[i].co
            samples.append([round(w.x, 4), round(w.y, 4), round(w.z, 4)])
        eval_obj.to_mesh_clear()
        return samples
    except Exception:
        return []


# ===================================================================
# COLLISION DETECTION — BVHTree
# ===================================================================

def detect_collisions(objects):
    """Exact polygon-level collision detection via AABB broad-phase + BVHTree."""
    results = []
    mesh_objs = [o for o in objects if o.type == 'MESH']
    
    # 1. Broad-phase AABB computation
    bboxes = {}
    for obj in mesh_objs:
        corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
        min_pt = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
        max_pt = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
        bboxes[obj.name] = (obj, min_pt, max_pt)
        
    names = list(bboxes.keys())
    
    # Pairwise broad-phase checks
    potential_pairs = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            o1, min1, max1 = bboxes[names[i]]
            o2, min2, max2 = bboxes[names[j]]
            
            # AABB intersection test
            if (min1.x <= max2.x and max1.x >= min2.x and
                min1.y <= max2.y and max1.y >= min2.y and
                min1.z <= max2.z and max1.z >= min2.z):
                potential_pairs.append((o1, o2))
                
    if not potential_pairs:
        return []

    # 2. Narrow-phase (BVHTree)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    trees = {}
    
    def get_tree(obj):
        if obj.name not in trees:
            try:
                eval_obj = obj.evaluated_get(depsgraph)
                trees[obj.name] = BVHTree.FromObject(eval_obj, depsgraph, deform=True, render=False)
                eval_obj.to_mesh_clear()
            except Exception:
                trees[obj.name] = None
        return trees[obj.name]

    for obj1, obj2 in potential_pairs:
        tree1 = get_tree(obj1)
        tree2 = get_tree(obj2)
        
        if tree1 and tree2:
            overlaps = tree1.overlap(tree2)
            if overlaps:
                dist_mm = (obj1.location - obj2.location).length * 1000
                severity = 'CRITICAL' if len(overlaps) > 50 else ('HIGH' if len(overlaps) > 10 else 'MEDIUM')
                results.append({
                    'objects': [obj1.name, obj2.name],
                    'overlap_polygons': len(overlaps),
                    'centre_distance_mm': round(dist_mm, 3),
                    'severity': severity,
                    'suggestion': f"Inspect {obj1.name} and {obj2.name} for intersection and adjust locations.",
                })

    return results


# ===================================================================
# SPACING CHECK
# ===================================================================

def check_spacing(objects, expected_mm=7.0):
    """Check link-to-link spacing against expected value."""
    issues = []
    for i in range(len(objects) - 1):
        a, b = objects[i], objects[i + 1]
        if a.type != 'MESH' or b.type != 'MESH':
            continue
        dist_mm = (a.location - b.location).length * 1000
        deviation = abs(dist_mm - expected_mm)
        if deviation > expected_mm * 0.2:
            severity = 'HIGH' if deviation > expected_mm * 0.5 else 'MEDIUM'
            issues.append({
                'pair': f"{a.name} → {b.name}",
                'actual_mm': round(dist_mm, 2),
                'expected_mm': expected_mm,
                'deviation_mm': round(deviation, 2),
                'severity': severity,
            })
    return issues


# ===================================================================
# FAST DIRECT API ANALYSIS
# ===================================================================

class FastSceneAnalyzer:
    """
    Fast issue-focused scene analysis using Blender data directly.

    This is a compact path for realtime UI and AI summaries. It does not
    replace analyze_scene(), which remains the rich offline/report export.
    """

    def __init__(self, scene=None):
        self.scene = scene or bpy.context.scene
        self.depsgraph = bpy.context.evaluated_depsgraph_get()

    def analyze(self, selected_only=False):
        """Analyze visible or selected objects and return compact issue data."""
        objects = self._target_objects(selected_only)
        mesh_objects = [obj for obj in objects if obj.type == 'MESH']
        object_entries = [self.analyze_object(obj) for obj in objects]

        collisions = self.detect_collisions_fast(mesh_objects)
        spacing_issues = self.check_spacing_fast(mesh_objects)
        issues = self._collect_issues(object_entries, collisions, spacing_issues)

        return {
            'metadata': {
                'timestamp': datetime.utcnow().replace(microsecond=0).isoformat() + 'Z',
                'scene_name': self.scene.name,
                'selected_only': selected_only,
                'object_count': len(objects),
                'mesh_object_count': len(mesh_objects),
                'blender_version': '.'.join(str(v) for v in bpy.app.version),
                'analysis_mode': 'FAST_DIRECT_API',
            },
            'objects': object_entries,
            'analysis': {
                'issues': issues,
                'issue_count': len(issues),
                'objects_with_issues': self._issue_object_names(issues),
                'collision_pairs': collisions,
                'spacing_issues': spacing_issues,
                'non_manifold_object_count': sum(
                    1 for entry in object_entries
                    if entry.get('mesh', {}).get('non_manifold_edges', 0) > 0
                ),
                'zero_area_object_count': sum(
                    1 for entry in object_entries
                    if entry.get('mesh', {}).get('zero_area_faces', 0) > 0
                ),
                'casting_ready': len(issues) == 0,
            },
            'summary': self._summary(len(objects), len(mesh_objects), issues),
        }

    def analyze_changed_objects(self, depsgraph):
        """
        Analyze objects present in a depsgraph update set.

        Intended for depsgraph_update_post callbacks. Returns the same compact
        shape as analyze(), scoped to the changed objects only.
        """
        changed = []
        seen = set()

        for update in getattr(depsgraph, 'updates', []):
            obj = getattr(update, 'id', None)
            if not isinstance(obj, bpy.types.Object):
                continue
            if obj.name in seen or obj.hide_viewport:
                continue
            seen.add(obj.name)
            changed.append(obj)

        object_entries = [self.analyze_object(obj) for obj in changed]
        issues = self._collect_issues(object_entries, [], [])

        return {
            'metadata': {
                'timestamp': datetime.utcnow().replace(microsecond=0).isoformat() + 'Z',
                'scene_name': self.scene.name,
                'object_count': len(changed),
                'mesh_object_count': len([obj for obj in changed if obj.type == 'MESH']),
                'analysis_mode': 'FAST_DIRECT_API_CHANGED_OBJECTS',
            },
            'objects': object_entries,
            'analysis': {
                'issues': issues,
                'issue_count': len(issues),
                'objects_with_issues': self._issue_object_names(issues),
                'collision_pairs': [],
                'spacing_issues': [],
                'casting_ready': len(issues) == 0,
            },
            'summary': self._summary(
                len(changed),
                len([obj for obj in changed if obj.type == 'MESH']),
                issues,
            ),
        }

    def analyze_object(self, obj):
        """Analyze one object with lightweight geometry and material checks."""
        entry = {
            'name': obj.name,
            'type': obj.type,
            'location': [round(v, 4) for v in obj.location],
            'dimensions_mm': [round(v * 1000, 2) for v in obj.dimensions],
            'visible': not obj.hide_viewport,
            'materials': [
                slot.material.name
                for slot in obj.material_slots
                if slot.material
            ],
            'mesh': {},
            'has_issues': False,
        }

        if obj.type != 'MESH':
            return entry

        quality = self._mesh_quality_counts(obj)
        entry['mesh'] = {
            'vertices': len(obj.data.vertices),
            'edges': len(obj.data.edges),
            'faces': len(obj.data.polygons),
            'non_manifold_edges': quality['non_manifold_edges'],
            'zero_area_faces': quality['zero_area_faces'],
            'watertight': quality['non_manifold_edges'] == 0 and quality['zero_area_faces'] == 0,
        }
        entry['has_issues'] = not entry['mesh']['watertight']
        return entry

    def detect_collisions_fast(self, objects):
        """Detect mesh collisions with AABB broad-phase and BVHTree overlap."""
        mesh_objs = [obj for obj in objects if obj.type == 'MESH']
        if len(mesh_objs) < 2:
            return []

        potential_pairs = self._aabb_pairs(mesh_objs)
        if not potential_pairs:
            return []

        trees = {}

        def get_tree(obj):
            if obj.name in trees:
                return trees[obj.name]
            try:
                eval_obj = obj.evaluated_get(self.depsgraph)
                trees[obj.name] = BVHTree.FromObject(
                    eval_obj,
                    self.depsgraph,
                    deform=True,
                    render=False,
                )
            except Exception:
                trees[obj.name] = None
            return trees[obj.name]

        results = []
        for obj1, obj2 in potential_pairs:
            tree1 = get_tree(obj1)
            tree2 = get_tree(obj2)
            overlaps = tree1.overlap(tree2) if tree1 and tree2 else []
            if overlaps:
                severity = 'CRITICAL' if len(overlaps) > 50 else ('HIGH' if len(overlaps) > 10 else 'MEDIUM')
                issue_type = 'collision'
                message = 'BVHTree polygon overlap'
            else:
                severity = 'LOW'
                issue_type = 'potential_collision'
                message = 'AABB overlap; inspect geometry for possible intersection'
            results.append({
                'type': issue_type,
                'objects': [obj1.name, obj2.name],
                'overlap_polygons': len(overlaps),
                'centre_distance_mm': round((obj1.location - obj2.location).length * 1000, 3),
                'severity': severity,
                'broad_phase_only': not bool(overlaps),
                'message': message,
            })
        return results

    def check_spacing_fast(self, objects, expected_mm=7.0):
        """Compact wrapper around the existing spacing heuristic."""
        return check_spacing(objects, expected_mm=expected_mm)

    def _target_objects(self, selected_only):
        if selected_only:
            return list(bpy.context.selected_objects)
        return [obj for obj in self.scene.objects if not obj.hide_viewport]

    def _mesh_quality_counts(self, obj):
        if obj.type != 'MESH':
            return {'non_manifold_edges': 0, 'zero_area_faces': 0}

        bm = bmesh.new()
        try:
            eval_obj = obj.evaluated_get(self.depsgraph)
            eval_mesh = eval_obj.to_mesh()
            bm.from_mesh(eval_mesh)
            return {
                'non_manifold_edges': sum(1 for edge in bm.edges if not edge.is_manifold),
                'zero_area_faces': sum(1 for face in bm.faces if face.calc_area() < 1e-8),
            }
        except Exception:
            return {'non_manifold_edges': 0, 'zero_area_faces': 0}
        finally:
            bm.free()
            try:
                eval_obj.to_mesh_clear()
            except Exception:
                pass

    def _aabb_pairs(self, mesh_objs):
        bboxes = {}
        for obj in mesh_objs:
            corners = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
            min_pt = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
            max_pt = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
            bboxes[obj.name] = (obj, min_pt, max_pt)

        pairs = []
        names = list(bboxes.keys())
        for i in range(len(names)):
            for j in range(i + 1, len(names)):
                obj1, min1, max1 = bboxes[names[i]]
                obj2, min2, max2 = bboxes[names[j]]
                if (min1.x <= max2.x and max1.x >= min2.x and
                    min1.y <= max2.y and max1.y >= min2.y and
                    min1.z <= max2.z and max1.z >= min2.z):
                    pairs.append((obj1, obj2))
        return pairs

    def _collect_issues(self, object_entries, collisions, spacing_issues):
        issues = []
        for entry in object_entries:
            mesh = entry.get('mesh', {})
            non_manifold = mesh.get('non_manifold_edges', 0)
            zero_area = mesh.get('zero_area_faces', 0)
            if non_manifold:
                issues.append({
                    'type': 'non_manifold',
                    'object': entry['name'],
                    'count': non_manifold,
                    'severity': 'HIGH' if non_manifold > 10 else 'MEDIUM',
                    'message': f"{entry['name']} has {non_manifold} non-manifold edges",
                })
            if zero_area:
                issues.append({
                    'type': 'zero_area_faces',
                    'object': entry['name'],
                    'count': zero_area,
                    'severity': 'MEDIUM',
                    'message': f"{entry['name']} has {zero_area} zero-area faces",
                })

        for collision in collisions:
            kind = collision.get('type', 'collision')
            objects = collision.get('objects', [])
            if collision.get('broad_phase_only'):
                message = (
                    f"Potential collision between {', '.join(objects)} "
                    "(bounding boxes overlap; polygon overlap not confirmed)"
                )
            else:
                message = (
                    f"Collision between {', '.join(objects)} "
                    f"({collision.get('overlap_polygons', 0)} overlapping polygons)"
                )
            issues.append({
                'type': kind,
                'objects': objects,
                'severity': collision.get('severity', 'MEDIUM'),
                'count': collision.get('overlap_polygons', 0),
                'message': message,
            })

        for spacing in spacing_issues:
            issues.append({
                'type': 'spacing',
                'pair': spacing.get('pair', ''),
                'severity': spacing.get('severity', 'MEDIUM'),
                'actual_mm': spacing.get('actual_mm'),
                'expected_mm': spacing.get('expected_mm'),
                'message': (
                    f"Spacing issue {spacing.get('pair', '')}: "
                    f"{spacing.get('actual_mm')}mm actual, {spacing.get('expected_mm')}mm expected"
                ),
            })
        return issues

    def _summary(self, object_count, mesh_count, issues):
        if not issues:
            return f"Analyzed {object_count} objects ({mesh_count} mesh). No issues found."

        counts = {}
        for issue in issues:
            kind = issue.get('type', 'unknown')
            counts[kind] = counts.get(kind, 0) + 1

        parts = [f"{count} {kind.replace('_', ' ')}" for kind, count in sorted(counts.items())]
        return (
            f"Analyzed {object_count} objects ({mesh_count} mesh). "
            f"Found {len(issues)} issues: {', '.join(parts)}."
        )

    def _issue_object_names(self, issues):
        names = set()
        for issue in issues:
            if issue.get('object'):
                names.add(issue['object'])
            for obj_name in issue.get('objects', []):
                names.add(obj_name)
        return sorted(names)


def analyze_scene_fast(selected_only=False):
    """Run fast direct Blender API analysis and return compact issue data."""
    return FastSceneAnalyzer().analyze(selected_only=selected_only)


def analyze_changed_objects(depsgraph):
    """Run fast analysis for objects present in a depsgraph update set."""
    return FastSceneAnalyzer().analyze_changed_objects(depsgraph)


def compact_summary_for_ai(analysis):
    """Convert fast analysis dict into a compact text summary for AI calls."""
    meta = analysis.get('metadata', {})
    data = analysis.get('analysis', {})
    issues = data.get('issues', [])

    lines = [
        "Blender jewelry scene analysis:",
        f"- Scene: {meta.get('scene_name', 'Unknown')}",
        f"- Mode: {meta.get('analysis_mode', 'unknown')}",
        f"- Objects: {meta.get('object_count', 0)} total, {meta.get('mesh_object_count', 0)} mesh",
        f"- Issue count: {len(issues)}",
        f"- Casting ready: {'yes' if data.get('casting_ready') else 'no'}",
    ]

    if analysis.get('summary'):
        lines.append(f"- Summary: {analysis['summary']}")

    if issues:
        lines.append("")
        lines.append("Issues:")
        for index, issue in enumerate(issues[:25], start=1):
            severity = issue.get('severity', 'UNKNOWN')
            message = issue.get('message') or issue.get('type', 'issue')
            lines.append(f"{index}. [{severity}] {message}")
        if len(issues) > 25:
            lines.append(f"... {len(issues) - 25} additional issues omitted from compact summary.")

    return "\n".join(lines)


# ===================================================================
# MATERIAL READER
# ===================================================================

def read_material(mat):
    """Extract Principled BSDF properties from a material."""
    info = {'name': mat.name}
    if not mat.use_nodes:
        return info
    for node in mat.node_tree.nodes:
        if node.type == 'BSDF_PRINCIPLED':
            for slot_name in ('Base Color', 'Metallic', 'Roughness', 'Transmission',
                              'IOR', 'Specular', 'Emission Strength'):
                if slot_name in node.inputs:
                    val = node.inputs[slot_name].default_value
                    if hasattr(val, '__len__'):
                        info[slot_name.lower().replace(' ', '_')] = [round(v, 3) for v in val[:3]]
                    else:
                        info[slot_name.lower().replace(' ', '_')] = round(val, 3)
            break
    return info


# ===================================================================
# LIGHT READER
# ===================================================================

def read_light(obj):
    """Extract light properties."""
    light = obj.data
    info = {
        'name': obj.name,
        'type': light.type,
        'energy_w': round(light.energy, 1),
        'location': [round(v, 3) for v in obj.location],
    }
    if hasattr(light, 'color'):
        info['color'] = [round(v, 3) for v in light.color[:3]]
    if light.type == 'AREA':
        info['shape'] = light.shape
        info['size_m'] = round(light.size, 3)
    elif light.type in ('SPOT', 'SUN'):
        if hasattr(light, 'spot_size'):
            info['spot_angle_deg'] = round(math.degrees(light.spot_size), 1)
    return info


# ===================================================================
# FULL SCENE EXPORT
# ===================================================================

def analyze_scene(selected_only=False, export_profile='AI_OPTIMIZED'):
    """Return a complete structured dict describing the Blender scene."""
    scene = bpy.context.scene
    all_objects = (
        bpy.context.selected_objects if selected_only
        else [o for o in scene.objects if not o.hide_viewport]
    )

    # Pre-compute mesh quality and volume cache
    quality_cache = {}
    volume_cache = {}
    for obj in all_objects:
        if obj.type == 'MESH':
            quality_cache[obj.name] = get_mesh_quality(obj)
            volume_cache[obj.name] = get_true_volume(obj)

    # ---- Metadata ----
    data = {
        'metadata': {
            'timestamp': datetime.utcnow().replace(microsecond=0).isoformat() + 'Z',
            'scene_name': scene.name,
            'unit_system': scene.unit_settings.system,
            'unit_scale': scene.unit_settings.scale_length,
            'object_count': len(all_objects),
            'blender_version': '.'.join(str(v) for v in bpy.app.version),
        },
        'render': {
            'engine': scene.render.engine,
            'resolution': [scene.render.resolution_x, scene.render.resolution_y],
            'samples': getattr(scene.cycles, 'samples', None) if scene.render.engine == 'CYCLES' else None,
            'fps': scene.render.fps,
        },
        'camera': {},
        'world': {},
        'lights': [],
        'objects': [],
        'relationships': {},
        'analysis': {},
        'heuristic_description': '',
    }

    # ---- Camera ----
    cam = scene.camera
    if cam:
        data['camera'] = {
            'name': cam.name,
            'location': [round(v, 3) for v in cam.location],
            'rotation_euler': [round(v, 3) for v in cam.rotation_euler],
            'lens_mm': round(cam.data.lens, 1) if cam.data.type == 'PERSP' else None,
            'sensor_width': round(cam.data.sensor_width, 1),
            'clip_start': round(cam.data.clip_start, 4),
            'clip_end': round(cam.data.clip_end, 3),
            'type': cam.data.type,
        }

    # ---- World / HDRI ----
    world = scene.world
    if world and world.use_nodes:
        data['world']['name'] = world.name
        for node in world.node_tree.nodes:
            if node.type == 'BACKGROUND':
                data['world']['strength'] = round(node.inputs['Strength'].default_value, 3)
                col = node.inputs['Color'].default_value
                data['world']['color'] = [round(v, 3) for v in col[:3]]
            if node.type == 'TEX_ENVIRONMENT' and node.image:
                data['world']['hdri'] = node.image.name

    # ---- Lights ----
    data['lights'] = [read_light(obj) for obj in all_objects if obj.type == 'LIGHT']

    # ---- Objects ----
    for obj in all_objects:
        entry = {
            'name': obj.name,
            'type': obj.type,
            'location': [round(v, 4) for v in obj.location],
            'rotation_euler_rad': [round(v, 4) for v in obj.rotation_euler],
            'scale': [round(v, 3) for v in obj.scale],
            'dimensions_mm': [round(v * 1000, 2) for v in obj.dimensions],
            'collections': [c.name for c in obj.users_collection],
            'parent': obj.parent.name if obj.parent else None,
            'visible': not obj.hide_viewport,
        }

        if obj.type == 'MESH':
            q = quality_cache[obj.name]
            nm_count = len(q['non_manifold_edges'])
            entry['mesh'] = {
                'vertices': len(obj.data.vertices),
                'edges': len(obj.data.edges),
                'faces': len(obj.data.polygons),
                'volume_mm3': round(volume_cache[obj.name], 2),
                'non_manifold_edges': nm_count,
                'zero_area_faces': q['zero_area_faces'],
                'watertight': q['watertight'],
                'sampled_vertices': sample_vertices(obj, 8) if export_profile in ('DETAILED', 'MANUFACTURING') else [],
            }

        entry['materials'] = [
            read_material(slot.material)
            for slot in obj.material_slots if slot.material
        ]

        entry['modifiers'] = []
        for mod in obj.modifiers:
            m = {'name': mod.name, 'type': mod.type}
            if mod.type == 'BEVEL':
                m['width_mm'] = round(mod.width * 1000, 2)
                m['segments'] = mod.segments
            elif mod.type == 'SUBSURF':
                m['levels'] = mod.levels
            elif mod.type == 'ARRAY':
                m['count'] = mod.count
            entry['modifiers'].append(m)

        data['objects'].append(entry)

    # ---- Analysis & Heuristics ----
    mesh_objs = [obj for obj in all_objects if obj.type == 'MESH']

    def _issues(obj):
        q = quality_cache.get(obj.name, {})
        return len(q.get('non_manifold_edges', [])) + q.get('zero_area_faces', 0)

    # Simple Manufacturing Check
    casting_ready = all(_issues(o) == 0 for o in mesh_objs)

    data['analysis'] = {
        'collisions': detect_collisions(mesh_objs),
        'spacing_issues': check_spacing(mesh_objs),
        'total_volume_mm3': round(sum(volume_cache.values()), 2),
        'total_mesh_issues': sum(_issues(o) for o in mesh_objs),
        'casting_ready': casting_ready,
        'mesh_object_count': len(mesh_objs),
        'light_count': len([o for o in all_objects if o.type == 'LIGHT']),
    }

    # ---- Relationships ----
    for obj in all_objects:
        data['relationships'][obj.name] = {
            'parent': obj.parent.name if obj.parent else None,
            'children': [c.name for c in obj.children] if hasattr(obj, 'children') else [],
        }

    # ---- Heuristic Description ----
    desc = []
    if len(mesh_objs) > 10 and any('link' in o.name.lower() or 'chain' in o.name.lower() for o in mesh_objs):
        desc.append(f"- Chain or bracelet assembly with {len(mesh_objs)} links")
    elif len(mesh_objs) < 5 and any('ring' in o.name.lower() for o in mesh_objs):
        desc.append("- Ring design")
    else:
        desc.append(f"- Jewelry assembly with {len(mesh_objs)} parts")

    if any('clasp' in o.name.lower() for o in mesh_objs):
        desc.append("- Includes a clasp mechanism")
        
    all_mats = [m for o in data['objects'] for m in o.get('materials', [])]
    if sum(1 for m in all_mats if m.get('metallic', 0) > 0.5) > 0:
        desc.append("- Uses metallic materials (likely gold/silver/platinum)")
        
    desc.append("- Intended for casting" if casting_ready else "- NOT ready for casting (mesh issues present)")
    data['heuristic_description'] = "\n".join(desc)

    return data

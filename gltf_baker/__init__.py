import os
import shutil
import sys
import tempfile

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty
from bpy_extras.io_utils import ExportHelper

from . import postprocess
from .naming import versioned_path

DEFAULT_KTX = r'C:\Program Files\KTX-Software\bin\ktx.exe'
BUNDLED_KTX = os.path.join(os.path.dirname(__file__), 'bin', 'windows-x64', 'ktx.exe') if sys.platform == 'win32' else ''
CATEGORIES = [(k, k.capitalize(), '') for k in ('nodes', 'meshes', 'materials', 'images', 'animations', 'cameras', 'skins')]


class GltfBakerPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__
    ktx_path: StringProperty(name='ktx executable', subtype='FILE_PATH',
                             description='Override the bundled ktx CLI. Empty: use the bundled one')

    def draw(self, context):
        self.layout.prop(self, 'ktx_path')


class GltfBakerSettings(bpy.types.PropertyGroup):
    format: EnumProperty(name='Format', items=[('GLB', 'glTF Binary (.glb)', ''),
                                               ('GLTF_SEPARATE', 'glTF Separate (.gltf + .bin + textures)', '')])
    use_selection: BoolProperty(name='Selected Only')
    use_visible: BoolProperty(name='Visible Only')
    export_apply: BoolProperty(name='Apply Modifiers', default=True)
    export_animations: BoolProperty(name='Animations', default=True)
    versioning: BoolProperty(name='Version Filenames', default=True,
                             description='Write name_v01, name_v02… instead of overwriting')

    draco: BoolProperty(name='Draco Compression', default=True)
    draco_level: IntProperty(name='Level', default=6, min=0, max=10)
    draco_position: IntProperty(name='Position Bits', default=14, min=0, max=30)
    draco_normal: IntProperty(name='Normal Bits', default=10, min=0, max=30)
    draco_texcoord: IntProperty(name='UV Bits', default=12, min=0, max=30)

    ktx: BoolProperty(name='KTX2 Textures', default=True)
    ktx_codec: EnumProperty(name='Codec', default='AUTO', items=[
        ('AUTO', 'Auto', 'UASTC for normal maps, ETC1S for the rest'),
        ('ETC1S', 'ETC1S', 'Smallest files, lower quality'),
        ('UASTC', 'UASTC', 'Higher quality, larger files')])
    ktx_etc1s_quality: IntProperty(name='ETC1S Quality', default=128, min=1, max=255,
                                   description='Higher is better quality, bigger file')
    ktx_uastc_quality: IntProperty(name='UASTC Quality', default=2, min=0, max=4)
    ktx_zstd: IntProperty(name='UASTC Zstd Level', default=18, min=0, max=22, description='0 disables')
    ktx_mipmaps: BoolProperty(name='Generate Mipmaps', default=True)
    ktx_max_size: IntProperty(name='Max Size', default=2048, min=0, max=16384, subtype='PIXEL',
                              description='Downscale larger textures. 0: no limit')

    naming: BoolProperty(name='Naming Rules', default=True)
    naming_categories: EnumProperty(name='Apply To', items=CATEGORIES, options={'ENUM_FLAG'},
                                    default={'nodes', 'meshes', 'materials', 'images', 'animations'})
    naming_case: EnumProperty(name='Case', items=[('LOWER', 'lowercase', ''), ('UPPER', 'UPPERCASE', ''),
                                                  ('TITLE', 'Title', ''), ('KEEP', 'Keep', '')])
    naming_sep: EnumProperty(name='Separator', items=[('_', 'Underscore _', ''), ('-', 'Hyphen -', ''),
                                                      ('', 'None', '')])
    naming_prefix: StringProperty(name='Global Prefix')
    naming_suffix: StringProperty(name='Suffix')
    naming_strip_numeric: BoolProperty(name='Strip .001 Suffixes', default=True)
    naming_ascii: BoolProperty(name='ASCII Only', default=True, description='Turn accents into plain letters')

    last_path: StringProperty(subtype='FILE_PATH')


GltfBakerSettings.__annotations__.update(
    {f'prefix_{k}': StringProperty(name=f'{label} Prefix') for k, label, _ in CATEGORIES})


def draw_settings(layout, s):
    col = layout.column()
    col.prop(s, 'format')
    for p in ('use_selection', 'use_visible', 'export_apply', 'export_animations', 'versioning'):
        col.prop(s, p)
    for toggle, props in (('draco', ('draco_level', 'draco_position', 'draco_normal', 'draco_texcoord')),
                          ('ktx', ('ktx_codec', 'ktx_etc1s_quality', 'ktx_uastc_quality', 'ktx_zstd',
                                   'ktx_max_size', 'ktx_mipmaps')),
                          ('naming', ('naming_case', 'naming_sep', 'naming_prefix', 'naming_suffix',
                                      'naming_strip_numeric', 'naming_ascii', 'naming_categories',
                                      *(f'prefix_{k}' for k, _, _ in CATEGORIES if k in s.naming_categories)))):
        box = layout.box()
        box.prop(s, toggle)
        sub = box.column()
        sub.enabled = getattr(s, toggle)
        for p in props:
            sub.prop(s, p)


def export_objects(context, s):
    objs = context.selected_objects if s.use_selection else context.scene.objects
    return [o for o in objs if not s.use_visible or o.visible_get()]


def scene_checks(context, s):
    """Problems that silently ruin a glTF: unapplied scale, missing UVs or image files."""
    issues = []
    for o in export_objects(context, s):
        if any(abs(v - 1) > 1e-6 for v in o.scale):
            issues.append(f'{o.name}: unapplied scale {tuple(round(v, 3) for v in o.scale)}')
        if o.type == 'MESH' and o.data.materials and not o.data.uv_layers:
            issues.append(f'{o.name}: has materials but no UV map')
        for slot in o.material_slots:
            for n in (slot.material.node_tree.nodes if slot.material and slot.material.node_tree else ()):
                if n.type != 'TEX_IMAGE':
                    continue
                img = n.image
                if not img:
                    issues.append(f'{slot.material.name}: image node without image')
                elif (img.source == 'FILE' and not img.packed_file
                      and not os.path.isfile(bpy.path.abspath(img.filepath))):
                    issues.append(f'{img.name}: missing file {img.filepath}')
    return list(dict.fromkeys(issues))


def ktx_exe(context):
    addon = context.preferences.addons.get(__package__)
    pref = bpy.path.abspath(addon.preferences.ktx_path.strip().strip('"')) if addon else ''
    tried = []
    for path in (pref, BUNDLED_KTX, shutil.which('ktx'), DEFAULT_KTX):
        if not path:
            continue
        # Accept the install folder or its bin folder, not only the exe itself.
        for candidate in (path, os.path.join(path, 'ktx.exe'), os.path.join(path, 'bin', 'ktx.exe')):
            if os.path.isfile(candidate):
                return candidate
        tried.append(path)
    raise RuntimeError(f'ktx CLI not found (tried: {", ".join(tried)}). '
                       'Install KTX-Software or point the addon preferences to ktx.exe')


def export(context, path):
    """Yields (label, fraction) progress steps; returns (written path, post-process result)."""
    s = context.scene.gltf_baker
    yield 'Preparing export', 0
    base = path = bpy.path.ensure_ext(os.path.splitext(path)[0], '.glb' if s.format == 'GLB' else '.gltf')
    if s.versioning:
        path = versioned_path(path, (s.naming and s.naming_sep) or '_')
        if s.format == 'GLTF_SEPARATE':  # own folder per version, so textures never overwrite older ones
            path = os.path.join(os.path.splitext(path)[0], os.path.basename(path))
    naming = s.naming and dict(categories=s.naming_categories, case=s.naming_case, sep=s.naming_sep,
                               type_prefixes={k: getattr(s, f'prefix_{k}') for k, _, _ in CATEGORIES},
                               prefix=s.naming_prefix, suffix=s.naming_suffix,
                               strip_numeric=s.naming_strip_numeric, ascii_only=s.naming_ascii)
    ktx = s.ktx and dict(exe=ktx_exe(context), codec=s.ktx_codec, etc1s_quality=s.ktx_etc1s_quality,
                         uastc_quality=s.ktx_uastc_quality, zstd=s.ktx_zstd, mipmaps=s.ktx_mipmaps,
                         max_size=s.ktx_max_size)
    out_dir = os.path.dirname(path)
    # Export into a temp dir beside the chosen file so a failed or cancelled export writes nothing;
    # the version folder is only created once the files are ready to move.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(base)) as tmp:
        tmp_path = os.path.join(tmp, os.path.basename(path))
        yield 'Exporting glTF' + (' with Draco' if s.draco else ''), 0.02
        bpy.ops.export_scene.gltf(
            filepath=tmp_path, export_format=s.format, export_yup=True,
            use_selection=s.use_selection, use_visible=s.use_visible,
            export_apply=s.export_apply, export_animations=s.export_animations,
            export_image_format='AUTO',
            export_draco_mesh_compression_enable=s.draco,
            export_draco_mesh_compression_level=s.draco_level,
            export_draco_position_quantization=s.draco_position,
            export_draco_normal_quantization=s.draco_normal,
            export_draco_texcoord_quantization=s.draco_texcoord)
        result = yield from postprocess.scaled(postprocess.process(tmp_path, naming, ktx), 0.3, 0.68)
        yield 'Saving files', 0.98
        os.makedirs(out_dir, exist_ok=True)
        for name in os.listdir(tmp):
            os.replace(os.path.join(tmp, name), os.path.join(out_dir, name))
    s.last_path = base
    return path, result


def kb(n):
    return f'{n / 1024:.0f} KB' if n < 1024 ** 2 else f'{n / 1024 ** 2:.1f} MB'


def report_issues(op, issues):
    for issue in issues:
        op.report({'WARNING'}, issue)


def report_result(op, path, r):
    report_issues(op, r['warnings'])
    textures = sum(size for _, size in r['images'])
    total = os.path.getsize(path) + (0 if path.endswith('.glb') else r['geometry'] + textures)
    top = ', '.join(f'{name} {kb(size)}' for name, size in r['images'][:3])
    op.report({'INFO'}, f'Exported {os.path.basename(path)} ({kb(total)}) · '
                        f'geometry {kb(r["geometry"])} · textures {kb(textures)}' + (f' · largest: {top}' if top else ''))


def draw_progress(layout, wm):
    layout.progress(factor=wm.gltf_baker_progress, type='BAR', text=wm.gltf_baker_status)


def draw_status_bar(self, context):
    row = self.layout.row()
    row.ui_units_x = 22
    draw_progress(row, context.window_manager)
    self.layout.label(text='Cancel', icon='EVENT_ESC')


def set_progress(context, label='', factor=0.0):
    """Single progress state: an empty label means no export is running."""
    wm = context.window_manager
    wm.gltf_baker_status, wm.gltf_baker_progress = label, factor
    if context.workspace:
        context.workspace.status_text_set(draw_status_bar if label else None)
    for window in wm.windows:
        for area in window.screen.areas:
            area.tag_redraw()


class ExportRunner:
    """Shared by the export operators: runs export() one step per timer tick so the progress bar redraws."""

    @classmethod
    def poll(cls, context):
        return not context.window_manager.gltf_baker_status

    def start(self, context, path):
        report_issues(self, scene_checks(context, context.scene.gltf_baker))
        self.steps, self.timer = export(context, path), None
        if bpy.app.background:  # no event loop: run straight through
            while not (done := self.step(context)):
                pass
            return done
        self.timer = context.window_manager.event_timer_add(0.01, window=context.window)
        context.window_manager.modal_handler_add(self)
        set_progress(context, 'Starting export')
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'ESC' and event.value == 'PRESS':
            self.steps.close()  # unwinds export(): the temp dir is removed, nothing is written
            return self.finish(context, 'Export cancelled')
        if event.type != 'TIMER':
            return {'PASS_THROUGH'}
        return self.step(context) or {'RUNNING_MODAL'}

    def step(self, context):
        """Advance one step; returns the operator result once finished, else None."""
        try:
            label, factor = next(self.steps)
        except StopIteration as done:
            path, r = done.value
            report_result(self, path, r)
            return self.finish(context)
        except Exception as e:
            return self.finish(context, str(e))
        set_progress(context, label, factor)

    def finish(self, context, error=None):
        if self.timer:
            context.window_manager.event_timer_remove(self.timer)
        set_progress(context)
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        return {'FINISHED'}


class GLTF_BAKER_OT_check(bpy.types.Operator):
    """Check the objects to export for common glTF problems"""
    bl_idname = 'gltf_baker.check'
    bl_label = 'Check Scene'

    def execute(self, context):
        issues = scene_checks(context, context.scene.gltf_baker)
        report_issues(self, issues)
        if not issues:
            self.report({'INFO'}, 'No issues found')
        return {'FINISHED'}


class EXPORT_SCENE_OT_gltf_baker(ExportRunner, bpy.types.Operator, ExportHelper):
    """Export glTF with Y-up, Draco, KTX2 and naming rules"""
    bl_idname = 'export_scene.gltf_baker'
    bl_label = 'Export glTF (Baker)'
    filename_ext = '.glb'
    filter_glob: StringProperty(default='*.glb;*.gltf', options={'HIDDEN'})

    def invoke(self, context, event):
        if context.scene.gltf_baker.last_path:
            self.filepath = context.scene.gltf_baker.last_path
            context.window_manager.fileselect_add(self)
            return {'RUNNING_MODAL'}
        return super().invoke(context, event)

    def draw(self, context):
        draw_settings(self.layout, context.scene.gltf_baker)

    def execute(self, context):
        return self.start(context, self.filepath)


class GLTF_BAKER_OT_reexport(ExportRunner, bpy.types.Operator):
    """Re-export to the last path with the current settings"""
    bl_idname = 'gltf_baker.reexport'
    bl_label = 'Re-export'

    @classmethod
    def poll(cls, context):
        return super().poll(context) and bool(context.scene.gltf_baker.last_path)

    def execute(self, context):
        return self.start(context, context.scene.gltf_baker.last_path)


class VIEW3D_PT_gltf_baker(bpy.types.Panel):
    bl_label = 'glTF Baker'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'glTF Baker'

    def draw(self, context):
        s = context.scene.gltf_baker
        if context.window_manager.gltf_baker_status:
            draw_progress(self.layout, context.window_manager)
        row = self.layout.row(align=True)
        row.operator(EXPORT_SCENE_OT_gltf_baker.bl_idname, text='Export…', icon='EXPORT')
        row.operator(GLTF_BAKER_OT_reexport.bl_idname, icon='FILE_REFRESH')
        self.layout.operator(GLTF_BAKER_OT_check.bl_idname, icon='CHECKMARK')
        if s.last_path:
            self.layout.label(text=bpy.path.basename(s.last_path), icon='FILE')
        draw_settings(self.layout, s)


def menu_export(self, context):
    self.layout.operator(EXPORT_SCENE_OT_gltf_baker.bl_idname, text='glTF Baker (.glb/.gltf)')


classes = (GltfBakerPreferences, GltfBakerSettings, EXPORT_SCENE_OT_gltf_baker,
           GLTF_BAKER_OT_reexport, GLTF_BAKER_OT_check, VIEW3D_PT_gltf_baker)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.gltf_baker = PointerProperty(type=GltfBakerSettings)
    bpy.types.WindowManager.gltf_baker_status = StringProperty()
    bpy.types.WindowManager.gltf_baker_progress = FloatProperty(subtype='FACTOR', min=0, max=1)
    bpy.types.TOPBAR_MT_file_export.append(menu_export)


def unregister():
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    del bpy.types.Scene.gltf_baker
    del bpy.types.WindowManager.gltf_baker_status
    del bpy.types.WindowManager.gltf_baker_progress
    for c in reversed(classes):
        bpy.utils.unregister_class(c)

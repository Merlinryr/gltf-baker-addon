# blender --background --factory-startup --python tests/e2e_blender.py
import json
import os
import struct
import subprocess
import sys
import tempfile

import bpy

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import gltf_baker
from gltf_baker import postprocess
from gltf_baker.naming import format_name, versioned_path
from gltf_baker.postprocess import target_size

assert format_name('MyCube.001') == 'my_cube'
assert format_name('HTTPServer Mesh', case='TITLE', sep='') == 'HttpServerMesh'
assert format_name('Matériau-Bois', prefix='m_', suffix='_lod0') == 'm_materiau_bois_lod0'

gltf_baker.register()
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()


def make_image(name, size, colorspace):
    img = bpy.data.images.new(name, size, size)
    img.pixels = [0.5, 0.2, 0.8, 1.0] * size * size
    img.colorspace_settings.name = colorspace
    return img


bpy.ops.mesh.primitive_cube_add()
bpy.context.object.name = 'HeroCrate.001'
mat = bpy.data.materials.new('WoodMaterial')
mat.use_nodes = True
nt = mat.node_tree
bsdf = nt.nodes['Principled BSDF']
color = nt.nodes.new('ShaderNodeTexImage')
color.image = make_image('CrateColor', 64, 'sRGB')
nt.links.new(color.outputs['Color'], bsdf.inputs['Base Color'])
normal = nt.nodes.new('ShaderNodeTexImage')
normal.image = make_image('CrateNormal', 30, 'Non-Color')
nmap = nt.nodes.new('ShaderNodeNormalMap')
nt.links.new(normal.outputs['Color'], nmap.inputs['Color'])
nt.links.new(nmap.outputs['Normal'], bsdf.inputs['Normal'])
bpy.context.object.data.materials.append(mat)

out = tempfile.mkdtemp()
s = bpy.context.scene.gltf_baker
s.ktx_max_size = 32
s.prefix_meshes = 'sm_'
exe = gltf_baker.ktx_exe(bpy.context)
assert exe == gltf_baker.BUNDLED_KTX, exe

assert target_size(30, 30, 0) == (32, 32) and target_size(4096, 1024, 2048) == (2048, 512)
assert versioned_path(os.path.join(out, 'crate_v07.glb')).endswith('crate_v01.glb')

# Scene checks
crate = bpy.context.object
crate.scale = (2, 2, 2)
assert any('scale' in i for i in gltf_baker.scene_checks(bpy.context, s))
crate.scale = (1, 1, 1)
assert gltf_baker.scene_checks(bpy.context, s) == []

# GLB, exported twice: versioning + Draco + KTX2 + naming
for _ in range(2):
    assert bpy.ops.export_scene.gltf_baker(filepath=os.path.join(out, 'crate.glb')) == {'FINISHED'}
assert {'crate_v01.glb', 'crate_v02.glb'} <= set(os.listdir(out)), os.listdir(out)
gltf, bin_ = postprocess.read_glb(os.path.join(out, 'crate_v02.glb'))
assert {'KHR_draco_mesh_compression', 'KHR_texture_basisu'} <= set(gltf['extensionsRequired'])
assert [n['name'] for n in gltf['nodes']] == ['hero_crate'], gltf['nodes']
assert gltf['meshes'][0]['name'] == 'sm_cube', gltf['meshes']
assert gltf['materials'][0]['name'] == 'wood_material'
assert all(i['mimeType'] == 'image/ktx2' for i in gltf['images'])
assert all('source' not in t and 'KHR_texture_basisu' in t['extensions'] for t in gltf['textures'])
assert gltf['buffers'][0]['byteLength'] <= len(bin_) < gltf['buffers'][0]['byteLength'] + 4
ktx = os.path.join(out, 'check.ktx2')
for img in gltf['images']:
    v = gltf['bufferViews'][img['bufferView']]
    data = bin_[v['byteOffset']:v['byteOffset'] + v['byteLength']]
    assert struct.unpack_from('<II', data, 20) == (32, 32), img['name']
    open(ktx, 'wb').write(data)
    r = subprocess.run([exe, 'validate', ktx], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
os.remove(ktx)

# Separate: one folder per version, texture files named by the rules
s.format = 'GLTF_SEPARATE'
assert bpy.ops.export_scene.gltf_baker(filepath=os.path.join(out, 'crate.gltf')) == {'FINISHED'}
files = sorted(os.listdir(os.path.join(out, 'crate_v03')))
assert files == ['crate_color.ktx2', 'crate_normal.ktx2', 'crate_v03.bin', 'crate_v03.gltf'], files
res = postprocess.size_report(json.load(open(os.path.join(out, 'crate_v03', 'crate_v03.gltf'))), os.path.join(out, 'crate_v03'))
assert res['geometry'] > 0 and len(res['images']) == 2, res

# KTX off: PNG files still follow the naming rules
s.ktx = False
assert bpy.ops.export_scene.gltf_baker(filepath=os.path.join(out, 'crate.gltf')) == {'FINISHED'}
assert 'crate_color.png' in os.listdir(os.path.join(out, 'crate_v04'))
assert not any(f.startswith('tmp') for f in os.listdir(out)), os.listdir(out)
print('E2E OK')

# Cancel mid-export (what Esc does): nothing is written, temp dir removed
cancel_dir = tempfile.mkdtemp()
steps = gltf_baker.export(bpy.context, os.path.join(cancel_dir, 'cancel.glb'))
labels = [next(steps)[0] for _ in range(3)]
steps.close()
assert os.listdir(cancel_dir) == [], os.listdir(cancel_dir)
print('cancelled after', labels)
print('CANCEL OK')

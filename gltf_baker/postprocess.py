import json
import os
import struct
import subprocess
import tempfile
from urllib.parse import quote, unquote

from .naming import rename_gltf

GLB_MAGIC, JSON_CHUNK, BIN_CHUNK = 0x46546C67, 0x4E4F534A, 0x004E4942
SRGB_SLOTS = {'baseColorTexture', 'emissiveTexture', 'sheenColorTexture', 'specularColorTexture',
              'diffuseTexture', 'specularGlossinessTexture'}
EXT = {'image/png': '.png', 'image/jpeg': '.jpg'}


def pad4(b, fill=b'\0'):
    return b + fill * (-len(b) % 4)


def read_glb(path):
    with open(path, 'rb') as f:
        data = f.read()
    magic, _, length = struct.unpack_from('<III', data)
    if magic != GLB_MAGIC:
        raise ValueError(f'{path} is not a GLB file')
    off, gltf, bin_ = 12, None, b''
    while off < length:
        size, kind = struct.unpack_from('<II', data, off)
        chunk = data[off + 8:off + 8 + size]
        if kind == JSON_CHUNK:
            gltf = json.loads(chunk)
        elif kind == BIN_CHUNK:
            bin_ = chunk
        off += 8 + size
    return gltf, bin_


def write_glb(path, gltf, bin_):
    j = pad4(json.dumps(gltf, separators=(',', ':')).encode(), b' ')
    b = pad4(bin_)
    body = struct.pack('<II', len(j), JSON_CHUNK) + j
    if b:
        body += struct.pack('<II', len(b), BIN_CHUNK) + b
    with open(path, 'wb') as f:
        f.write(struct.pack('<III', GLB_MAGIC, 2, 12 + len(body)) + body)


def repack_bin(gltf, bin_, replaced):
    """Rebuild buffer 0 from its bufferViews, swapping in `replaced` {view index: bytes}."""
    out = bytearray()
    for i, view in enumerate(gltf.get('bufferViews', [])):
        start = view.get('byteOffset', 0)
        data = replaced.get(i, bin_[start:start + view['byteLength']])
        out += b'\0' * (-len(out) % 4)
        view['byteOffset'], view['byteLength'] = len(out), len(data)
        out += data
    gltf['buffers'][0]['byteLength'] = len(out)
    return bytes(out)


def texture_usage(gltf):
    """{texture index: (is_srgb, is_normal)} from material slots."""
    usage = {}

    def walk(node):
        for key, val in node.items():
            if isinstance(val, dict):
                if key.endswith('Texture') and 'index' in val:
                    srgb, normal = usage.get(val['index'], (False, False))
                    usage[val['index']] = (srgb or key in SRGB_SLOTS, normal or key == 'normalTexture')
                walk(val)

    for mat in gltf.get('materials', []):
        walk(mat)
    return usage


def image_size(data):
    """(width, height) of PNG or JPEG bytes."""
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return struct.unpack('>II', data[16:24])
    i = 2
    while i + 9 < len(data):
        marker, length = data[i + 1], struct.unpack('>H', data[i + 2:i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack('>HH', data[i + 5:i + 9])
            return w, h
        i += 2 + length
    raise ValueError('cannot read image size')


def target_size(w, h, max_size):
    """Fit within max_size (0 = no limit), rounded to multiples of 4 as KHR_texture_basisu requires."""
    s = min(1, max_size / max(w, h)) if max_size else 1
    return max(4, round(w * s / 4) * 4), max(4, round(h * s / 4) * 4)


def rename_image_files(gltf, base_dir):
    """Name external image files after their (renamed) glTF image, in two passes so names can swap safely."""
    moves = []
    for i, img in enumerate(gltf.get('images', [])):
        if 'uri' in img and 'name' in img:
            old = unquote(img['uri'])
            new = img['name'] + os.path.splitext(old)[1]
            if new != old:
                tmp = f'__rename_{i}'
                os.replace(os.path.join(base_dir, old), os.path.join(base_dir, tmp))
                moves.append((tmp, new, img))
    for tmp, new, img in moves:
        os.replace(os.path.join(base_dir, tmp), os.path.join(base_dir, new))
        img['uri'] = quote(new)


def size_report(gltf, base_dir):
    images = []
    for i, img in enumerate(gltf.get('images', [])):
        size = (gltf['bufferViews'][img['bufferView']]['byteLength'] if 'bufferView' in img
                else os.path.getsize(os.path.join(base_dir, unquote(img['uri']))))
        images.append((img.get('name', f'image {i}'), size, 'bufferView' in img))
    embedded = sum(size for _, size, inside in images if inside)
    geometry = sum(b['byteLength'] for b in gltf.get('buffers', [])) - embedded
    return {'geometry': geometry, 'images': sorted([(n, s) for n, s, _ in images], key=lambda x: -x[1])}


def ktx_args(srgb, uastc, o):
    args = ['create', '--format', 'R8G8B8A8_SRGB' if srgb else 'R8G8B8A8_UNORM',
            '--assign-tf', 'srgb' if srgb else 'linear']
    if o['mipmaps']:
        args.append('--generate-mipmap')
    if uastc:
        args += ['--encode', 'uastc', '--uastc-quality', str(o['uastc_quality'])]
        if o['zstd']:
            args += ['--zstd', str(o['zstd'])]
    else:
        args += ['--encode', 'basis-lz', '--qlevel', str(o['etc1s_quality'])]
    return args


def encode_ktx2(exe, data, ext, args):
    with tempfile.TemporaryDirectory() as tmp:
        src, dst = os.path.join(tmp, 'in' + ext), os.path.join(tmp, 'out.ktx2')
        with open(src, 'wb') as f:
            f.write(data)
        run = subprocess.run([exe, *args, src, dst], capture_output=True, text=True)
        if run.returncode:
            raise RuntimeError(f'ktx failed: {run.stderr.strip() or run.stdout.strip()}')
        with open(dst, 'rb') as f:
            return f.read()


def apply_ktx2(gltf, bin_, base_dir, o, warn):
    """Encode every PNG/JPEG image to KTX2 and switch textures to KHR_texture_basisu."""
    usage = {}
    for t, (srgb, normal) in texture_usage(gltf).items():
        src = gltf['textures'][t].get('source')
        if src is not None:
            s, n = usage.get(src, (False, False))
            usage[src] = (s or srgb, n or normal)

    replaced, converted = {}, set()
    images = gltf.get('images', [])
    for i, img in enumerate(images):
        srgb, normal = usage.get(i, (True, False))
        uastc = o['codec'] == 'UASTC' or (o['codec'] == 'AUTO' and normal)
        args = ktx_args(srgb, uastc, o)
        label = img.get('name', f'image {i}')
        yield f'Encoding {label} to KTX2 ({i + 1}/{len(images)})', i / len(images)
        if 'bufferView' in img:
            view = gltf['bufferViews'][img['bufferView']]
            start = view.get('byteOffset', 0)
            data, ext = bin_[start:start + view['byteLength']], EXT.get(img.get('mimeType'))
        else:
            path = os.path.join(base_dir, unquote(img['uri']))
            ext = os.path.splitext(path)[1].lower()
            ext = ext if ext in EXT.values() else None
            data = open(path, 'rb').read() if ext else None
        if not ext:
            warn(f'{label}: unsupported image type, left as is')
            continue
        w, h = image_size(data)
        tw, th = target_size(w, h, o['max_size'])
        if (tw, th) != (w, h):
            args += ['--width', str(tw), '--height', str(th)]
        ktx = encode_ktx2(o['exe'], data, ext, args)
        if 'bufferView' in img:
            replaced[img['bufferView']] = ktx
        else:
            ktx_name = os.path.splitext(unquote(img['uri']))[0] + '.ktx2'
            with open(os.path.join(base_dir, ktx_name), 'wb') as f:
                f.write(ktx)
            os.remove(path)
            img['uri'] = quote(ktx_name)
        img['mimeType'] = 'image/ktx2'
        converted.add(i)

    for tex in gltf.get('textures', []):
        if tex.get('source') in converted:
            tex.setdefault('extensions', {})['KHR_texture_basisu'] = {'source': tex.pop('source')}
    if converted:
        for key in ('extensionsUsed', 'extensionsRequired'):
            if 'KHR_texture_basisu' not in gltf.setdefault(key, []):
                gltf[key].append('KHR_texture_basisu')
    return repack_bin(gltf, bin_, replaced) if replaced else bin_


def scaled(steps, start, span):
    """Re-yield (label, fraction) steps remapped into [start, start + span]; returns the steps' result."""
    while True:
        try:
            label, f = next(steps)
        except StopIteration as done:
            return done.value
        yield label, start + span * f


def drain(steps):
    """Run (label, fraction) steps to the end and return their result."""
    while True:
        try:
            next(steps)
        except StopIteration as done:
            return done.value


def process(path, naming=None, ktx=None):
    """Post-process an exported .glb/.gltf in place, yielding (label, fraction) progress steps.
    Returns {'warnings', 'geometry', 'images'}."""
    warnings = []
    base_dir = os.path.dirname(path)
    yield 'Reading glTF', 0
    is_glb = path.lower().endswith('.glb')
    if is_glb:
        gltf, bin_ = read_glb(path)
    else:
        with open(path, encoding='utf-8') as f:
            gltf, bin_ = json.load(f), b''
    if naming:
        yield 'Applying naming rules', 0.05
        rename_gltf(gltf, **naming)
        if 'images' in naming['categories']:
            rename_image_files(gltf, base_dir)
    if ktx:
        bin_ = yield from scaled(apply_ktx2(gltf, bin_, base_dir, ktx, warnings.append), 0.1, 0.85)
    yield 'Writing file', 0.95
    if is_glb:
        write_glb(path, gltf, bin_)
    else:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(gltf, f, indent=2)
    return {'warnings': warnings, **size_report(gltf, base_dir)}

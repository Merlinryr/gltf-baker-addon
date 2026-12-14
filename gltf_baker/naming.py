import os
import re
import unicodedata

CASES = {'LOWER': str.lower, 'UPPER': str.upper, 'TITLE': str.capitalize, 'KEEP': lambda w: w}


def words(name, ascii_only=True, strip_numeric=True):
    if strip_numeric:
        name = re.sub(r'\.\d{3,}$', '', name)
    if ascii_only:
        name = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode()
    name = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', name)
    name = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', name)
    return [w for w in re.split(r'[\W_]+', name) if w]


def format_name(name, case='LOWER', sep='_', prefix='', suffix='', ascii_only=True, strip_numeric=True):
    body = sep.join(CASES[case](w) for w in words(name, ascii_only, strip_numeric))
    return f'{prefix}{body}{suffix}'


def rename_gltf(gltf, categories, type_prefixes=None, prefix='', **rule):
    """Rename every named entry of the given top-level glTF arrays; dedupes per array."""
    for key in categories:
        p = prefix + (type_prefixes or {}).get(key, '')
        seen = set()
        for item in gltf.get(key, []):
            if 'name' not in item:
                continue
            base = name = format_name(item['name'], prefix=p, **rule)
            n = 1
            while name in seen:
                name = f"{base}{rule.get('sep') or '_'}{n}"
                n += 1
            seen.add(name)
            item['name'] = name


def versioned_path(path, sep='_'):
    """crate.glb -> crate_v01.glb, or the next version after any crate_vNN file/folder beside it."""
    folder, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    stem = re.sub(rf'{re.escape(sep)}v\d+$', '', stem)
    pattern = re.compile(rf'^{re.escape(stem)}{re.escape(sep)}v(\d+)(\.\w+)?$', re.IGNORECASE)
    existing = os.listdir(folder) if os.path.isdir(folder) else []
    n = max((int(m[1]) for f in existing if (m := pattern.match(f))), default=0) + 1
    return os.path.join(folder, f'{stem}{sep}v{n:02d}{ext}')

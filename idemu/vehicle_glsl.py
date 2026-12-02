"""Fallback GLSL for stock ID6 vehicle material programs."""
from hashlib import sha256
from pathlib import Path
from shutil import copy2


# FNV-1a of the on-disk SGX payloads. Include the alternate vertex stages
# found alongside the shared fragments in the stock ID6 asset tree.
PROGRAMS = (
    ('04499d7e', '6e26eacb', 'BODY', 'BODY'),
    ('44068c4a', '6e26eacb', 'BODY', 'BODY'),
    ('fbadc25a', '6e26eacb', 'BODY', 'BODY'),
    ('53406209', '6e26eacb', 'BODY', 'BODY'),
    ('ceb3643a', '7fc573d3', 'PAINT_TRIM', 'REFLECTIVE'),
    ('3e4033fe', '7fc573d3', 'CHROME', 'REFLECTIVE'),
    ('7cf05726', 'ff16cdd0', 'BODY', 'BODY'),
    ('241d1834', 'ff16cdd0', 'BODY', 'BODY'),
    ('3dd4d686', 'fa1a4405', 'CHROME', 'REFLECTIVE'),
    ('d0462039', '79bac60d', 'RIM', 'REFLECTIVE'),
    ('bc9fafac', '92bceba1', 'TIRE', 'TIRE'),
    ('fde69ee5', 'bf202da9', 'BADGE', 'BADGE'),
    ('4ec3e180', 'a413bc8f', 'PLASTIC', 'SOLID'),
    ('41b7daf8', 'd8f5c7a0', 'PLASTIC', 'SOLID'),
    ('4267fbca', 'b1864cf4', 'FILLER', 'SOLID'),
    ('899afc82', 'b1864cf4', 'REAR_LAMP', 'SOLID'),
    ('acbb46c3', 'acc67730', 'GLASS_OPACITY', 'GLASS_ENV'),
    ('a61d6790', '20d5b99c', 'GLASS_OPAQUE', 'GLASS_ENV'),
    ('48cec662', '20d5b99c', 'GLASS_OPAQUE', 'GLASS_ENV'),
    ('7c95f5e8', '4f8b2cba', 'GLASS_OPACITY', 'GLASS'),
    ('7b5a1bd1', '4f8b2cba', 'GLASS_OPACITY', 'GLASS'),
    ('9838b8b1', '4f8b2cba', 'GLASS_OPACITY', 'GLASS'),
    ('46757517', 'f5db9ce8', 'GLASS_LAMP', 'GLASS_ENV'),
    ('f4b566d7', 'f5db9ce8', 'GLASS_LAMP', 'GLASS_ENV'),
    ('4c164561', 'f5db9ce8', 'GLASS_LAMP', 'GLASS_ENV'),
    ('e58ee179', '63c89c58', 'GROUND', 'GROUND'),
    ('46047711', '63c89c58', 'GROUND', 'GROUND'),
    ('6517d353', '63c89c58', 'GROUND', 'GROUND'),
    ('af2090ee', '63c89c58', 'GROUND', 'GROUND'),
    ('6934870e', '63c89c58', 'GROUND', 'GROUND'),
    ('d4d4c0c7', 'cb61210b', 'GROUND_LAMP', 'GROUND_FRONT'),
    ('0aab6f7b', '4a60e5e3', 'GROUND_LAMP', 'GROUND_REAR'),
    ('024148b8', '3005f630', 'COMPOSITE', 'COMPOSITE'),
    # BMW M vehicle programs from the F90 and models sharing its materials.
    ('94bec7ed', 'ece8581e', 'BODY', 'BODY'),
    ('7484e955', 'ece8581e', 'BODY', 'BODY'),
    ('bfa9d6e1', 'fa1a4405', 'PAINT_TRIM', 'REFLECTIVE'),
    ('d6b82b56', '4b2ac921', 'BODY', 'BODY'),
    ('d1825a54', '4b2ac921', 'BODY', 'BODY'),
    ('2879a47d', '102606b5', 'PAINT_TRIM', 'REFLECTIVE'),
    ('499bd6a5', 'c78a84c7', 'GLASS_OPACITY', 'GLASS_ENV'),
    ('499bd6a5', '8a5a2af0', 'GLASS_OPACITY', 'GLASS_ENV'),
    ('a41b2157', '20d5b99c', 'GLASS_OPAQUE', 'GLASS_ENV'),
    ('7c95f5e8', 'b1864cf4', 'GLASS_OPACITY', 'SOLID'),
    ('bca79b50', '05b16175', 'GLASS_LAMP', 'GLASS_ENV'),
    ('c06553a3', 'acc67730', 'CHROME', 'GLASS_ENV'),
    ('eecbf230', '79bac60d', 'RIM', 'REFLECTIVE'),
    ('bcd4b813', '8ce99991', 'TIRE', 'TIRE'),
    ('88511027', '738fdfec', 'BRAKE', 'BODY'),
    ('ba83d8c4', '738fdfec', 'BRAKE', 'BODY'),
    ('7cacf4b2', '79bac60d', 'PLASTIC', 'REFLECTIVE'),
    ('b924f61b', '79bac60d', 'PLASTIC', 'REFLECTIVE'),
    ('1d1dd2dd', '79bac60d', 'PLASTIC', 'REFLECTIVE'),
    ('6178aaa6', 'cd0517a5', 'PLASTIC', 'BODY'),
    # The xDrive platform floor and its normal-mapped chrome trim.
    ('24ded563', '5153381a', 'XDRIVE_PLATE', 'XDRIVE_PLATE'),
    ('1bdd8e48', '8cf266a0', 'XDRIVE_RING', 'XDRIVE_RING'),
)
TEMPLATES = Path(__file__).with_name('data') / 'vehicle_glsl'
# The verified F90 pair and the other vertex stage that shares its fragment.
F90_PAINT_STAGES = ('94bec7ed.vert', '7484e955.vert', 'ece8581e.frag')


def shader_sources(overrides, *, experimental_f90_paint=False):
    """Select complete replacement pairs while honoring existing shader overrides."""
    stages = {
        f'{digest}.{ext}': (ext, material)
        for vert, frag, vertex_material, fragment_material in PROGRAMS
        for digest, ext, material in ((vert, 'vert', vertex_material), (frag, 'frag', fragment_material))
    }
    blocked = {name for name in stages if (overrides / name).is_file()}
    pairs = [{f'{vert}.vert', f'{frag}.frag'} for vert, frag, _, _ in PROGRAMS]
    # Follow shared stages so no built-in stage is paired with a custom one.
    while True:
        linked = blocked.union(*(pair for pair in pairs if pair & blocked))
        if linked == blocked:
            break
        blocked = linked

    templates = {
        (family, ext): (TEMPLATES / f'{family}.{ext}').read_text(encoding='ascii')
        for family in ('vehicle', 'xdrive') for ext in ('vert', 'frag')
    }
    sources = {
        name: f'#version 120\n#define {material}\n'
              + templates['xdrive' if material.startswith('XDRIVE_') else 'vehicle', ext]
        for name, (ext, material) in stages.items() if name not in blocked
    }
    if experimental_f90_paint and all(name in sources for name in F90_PAINT_STAGES):
        for name in F90_PAINT_STAGES:
            ext = name.rsplit('.', 1)[1]
            sources[name] = (TEMPLATES / f'f90_paint.{ext}').read_text(encoding='ascii')
    return sources


def shader_key(overrides, *, experimental_f90_paint=False):
    """Replays store host uniform and attribute locations from the linked shaders."""
    overrides = Path(overrides)
    bundle = sha256()
    for name, source in sorted(shader_sources(overrides, experimental_f90_paint=experimental_f90_paint).items()):
        bundle.update(name.encode('ascii'))
        bundle.update(source.encode('ascii'))
    if overrides.is_dir():
        for path in sorted(overrides.iterdir()):
            if path.is_file() and path.suffix in ('.vert', '.frag'):
                bundle.update(path.name.encode('utf-8'))
                bundle.update(sha256(path.read_bytes()).digest())
    return bundle.hexdigest()


def stage_shaders(overrides, destination, *, experimental_f90_paint=False):
    overrides = Path(overrides)
    sources = shader_sources(overrides, experimental_f90_paint=experimental_f90_paint)
    if not sources:
        return str(overrides)

    destination = Path(destination)
    destination.mkdir()
    for name, source in sources.items():
        (destination / name).write_bytes(source.encode('ascii'))
    if overrides.is_dir():
        for path in overrides.iterdir():
            if path.is_file() and path.suffix in ('.vert', '.frag'):
                copy2(path, destination / path.name)
    return str(destination)

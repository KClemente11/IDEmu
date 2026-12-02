"""Match an extracted vehicle scene's factory shader pairs to IDEmu draws.

Run with the extracted vehicle/ directory and a checkout of nbt-evo-toolkit.
An optional gl.rec reports draws and uniform lookups from a cold boot recording.
"""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys


def fnv1a(data):
    value = 0x811C9DC5
    for byte in data:
        value = ((value ^ byte) * 0x01000193) & 0xFFFFFFFF
    return f"{value:08x}"


def read_scene(vehicle, toolkit, programs):
    sys.path.insert(0, str(toolkit.resolve()))
    from capabilities.vehicle_models.tools import rsvi_scene

    scene = rsvi_scene.scene_json(vehicle)
    raw = (vehicle / "scene.pbx").read_bytes()
    library = rsvi_scene.Msg(raw, 0, len(raw)).msg(3)
    shaders = {}
    for item in library.msgs(2):
        stages = []
        for field in (2, 3):
            name = item.str(field)
            if not name:
                stages.append(None)
                continue
            # Resources in scene.pbx use logical .vert/.frag names.
            resource = Path(name).name
            file = vehicle / "shaders" / (resource if resource.endswith(".shd") else resource + ".shd")
            if not file.is_file():
                stages.append({"resource": name, "missing": True})
                continue
            data = file.read_bytes()
            stages.append({"resource": name, "fnv1a": fnv1a(data), "sha256": sha256(data).hexdigest()})
        shaders[item.str(1)] = stages

    mesh_counts = Counter(node["material"] for node in scene["nodes"] if node.get("material"))
    materials = {}
    for name, material in scene["materials"].items():
        stages = shaders.get(material["shader"], [])
        pair = tuple(stage.get("fnv1a") if stage else None for stage in stages)
        textures = [
            {**texture, "asset": scene["bitmaps"].get(texture["bitmap"])}
            for texture in material["textures"]
        ]
        materials[name] = {
            **material, "textures": textures, "mesh_nodes": mesh_counts[name],
            "stages": stages, "bundled_glsl_pair": pair in programs,
        }
    return materials


def packets(capture):
    with capture.open("rb") as stream:
        while header := stream.read(4):
            if len(header) != 4:
                raise ValueError("Incomplete GL record length")
            length, = struct.unpack("<I", header)
            if length % 4 or length > 8 << 20:
                raise ValueError(f"Invalid GL record length {length}")
            data = memoryview(stream.read(length))
            if len(data) != length:
                raise ValueError("Incomplete GL record payload")
            offset = 0
            while offset < length:
                if length - offset < 8:
                    raise ValueError("Incomplete GL command header")
                opcode, words = struct.unpack_from("<II", data, offset)
                begin = offset + 8
                offset = begin + words * 4
                if offset > length:
                    raise ValueError("Incomplete GL command payload")
                yield opcode, data[begin:offset]


def recorded_draws(capture, material_pairs):
    shader_type, payloads, attachments, linked = {}, {}, defaultdict(set), {}
    frame = program = framebuffer = 0
    report = {}
    # The record holds guest commands and queries. It does not hold the replies
    # to uniform-location queries, so their names do not establish active uniforms.
    for op, args in packets(capture):
        if op == 75:  # OP_SHADERBIN
            shader, size = struct.unpack_from("<II", args)
            binary = args[8:8 + size]
            if len(binary) != size:
                raise ValueError("Incomplete shader binary")
            payloads[shader] = (fnv1a(binary), sha256(binary).hexdigest())
        elif op == 46:  # OP_CREATESHADER
            shader, stage = struct.unpack_from("<II", args)
            shader_type[shader] = stage
            payloads.pop(shader, None)
        elif op == 47:  # OP_CREATEPROGRAM
            handle, = struct.unpack_from("<I", args)
            attachments.pop(handle, None)
            linked.pop(handle, None)
        elif op in (34, 35):  # Attach/detach. A linked program can outlive its stages.
            handle, shader = struct.unpack_from("<II", args)
            if op == 34:
                attachments[handle].add(shader)
            else:
                attachments[handle].discard(shader)
        elif op == 37:  # Link
            handle, = struct.unpack_from("<I", args)
            stages = {shader_type.get(s): payloads.get(s) for s in attachments[handle]}
            linked[handle] = stages.get(0x8B31), stages.get(0x8B30)
        elif op == 33:
            program, = struct.unpack_from("<I", args)
        elif op == 30:
            _, framebuffer = struct.unpack_from("<II", args)
        elif op == 70:
            frame += 1
        elif op in (57, 58, 59):  # Draw arrays, draw elements, query a uniform location.
            handle = struct.unpack_from("<I", args)[0] if op == 59 else program
            pair = linked.get(handle)
            if not pair or None in pair:
                continue
            digests = tuple(stage[1] for stage in pair)
            if digests not in material_pairs:
                continue
            key = "/".join(stage[0] for stage in pair)
            info = report.setdefault(key, {
                "materials": material_pairs[digests], "sha256": digests,
                "draws": 0, "first_swap": None,
                "last_swap": None, "draws_by_framebuffer": Counter(), "uniform_lookups": set(),
            })
            if op == 59:
                size, = struct.unpack_from("<I", args, 4)
                info["uniform_lookups"].add(bytes(args[8:8 + size]).rstrip(b"\0").decode("ascii", "replace"))
            else:
                if info["first_swap"] is None:
                    info["first_swap"] = frame
                info["last_swap"] = frame
                info["draws"] += 1
                info["draws_by_framebuffer"][framebuffer] += 1
    for info in report.values():
        info["uniform_lookups"] = sorted(info["uniform_lookups"])
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    checkout = Path(__file__).resolve().parents[2]
    parser.add_argument("vehicle", type=Path, help="extracted vehicle/ containing scene.pbx and shaders/")
    parser.add_argument("--toolkit", type=Path, default=checkout.parent / "nbt-evo-toolkit")
    parser.add_argument("--capture", type=Path, help="IDEmu gl.rec from a cold boot")
    args = parser.parse_args()

    sys.path.insert(0, str(checkout))
    from idemu.vehicle_glsl import PROGRAMS

    materials = read_scene(args.vehicle, args.toolkit, {(v, f) for v, f, _, _ in PROGRAMS})
    result = {"materials": materials}
    if args.capture:
        material_pairs = defaultdict(list)
        for name, material in materials.items():
            stages = material["stages"]
            if len(stages) == 2 and all(stage and "sha256" in stage for stage in stages):
                material_pairs[tuple(stage["sha256"] for stage in stages)].append(name)
        result["recorded_programs"] = recorded_draws(args.capture, material_pairs)
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

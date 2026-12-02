"""Trace the linked F90 CARPAINT1 varyings and evaluate the fragment math.

Inputs are sampled texels and values at the fragment register boundary. Use
probe-native-shader.py to obtain the capture passed as the first argument.
The evaluator uses Python floats for the recovered arithmetic, before the
native half-precision store and final normalized-byte pack.
"""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import struct


SHADER_SHA256 = "e63aa05ec4e54df462510efac90e0e93bfd8746f227c661ee9bc3eb9aed3e226"
VERTEX_SHA256 = "8032607a2220728b0a607e46be80cc40071d02a422e12e0265c228f75bf2a5d6"
VERTEX_PROGRAM_SHA256 = "6a4a7442ba342ae2ba70b4dc63241f5db8b0d79666b5c0ac91c95986e7a4e8e6"
SAIL_PROJECTION_SHA256 = "2f0a242818462f2da7e066807c40288fd74a2052a5edbba967e6f8ed072630f5"
FRAGMENT_SECONDARY_SHA256 = "9cd4a1637ecc4e63d67a4bdb586f9ec5a4e79ffec3d8929984fa9d45964e0347"
RGB_TAIL_SHA256 = "f373e6a1055471649acff656a2cc6a9d22e8170ea1be1a1cf3e7a5beeb62f736"
RGB_TAIL_WORDS = 20
TEXTURE_STATE_REGISTERS = ((0, 12), (1, 16), (2, 20))
VARYINGS = {
    "varCoordUVColRG": (0, 4),
    "v_Refl": (4, 4),
    "v_LightSailR": (8, 4),
    "v_BaseShade": (12, 3),
}


def verify_linkage(vertex, fragment):
    program = bytes.fromhex(vertex["instructions"])
    if vertex["sha256"] != VERTEX_SHA256 or sha256(program).hexdigest() != VERTEX_PROGRAM_SHA256:
        raise ValueError("expected the finalized F90 factory CARPAINT1 vertex program")

    # Match stage symbols by logical varying index and component count, then
    # use the fragment interpolator order to assign packed F16 PA registers.
    for capture, storage in ((vertex, 5), (fragment, 6)):
        symbols = {item["name"]: bytes.fromhex(item["metadata"]) for item in capture["source_symbols"]}
        for name, (location, width) in VARYINGS.items():
            symbol = symbols[name]
            if symbol[3:5] != bytes((storage, 2)) or tuple(symbol[12:14]) != (location, width):
                raise ValueError(f"unexpected stage declaration for {name}")

    blob = bytes.fromhex(fragment["finalized"])
    base = struct.unpack_from("<I", blob, 0x10)[0] - 0xA4
    count, pointer = struct.unpack_from("<II", blob, 0x44)
    offset = pointer - base
    row = struct.Struct("<7I")
    if count != len(VARYINGS) or not 0 <= offset <= len(blob) - count * row.size:
        raise ValueError("unexpected fragment interpolator table")

    by_slot = {location // 4: (name, location, width) for name, (location, width) in VARYINGS.items()}
    result = {}
    pa_word = 0
    for i in range(count):
        _, _, slot, desc, mode, _, stride = row.unpack_from(blob, offset + i * row.size)
        name, location, width = by_slot.pop(slot)
        if (desc, mode, stride) != (0xFFFF0000 | width, 1, (width + 1) // 2):
            raise ValueError(f"unexpected interpolator format for {name}")
        result[name] = {"vertex_output_word": 4 + location, "fragment_pa_word": pa_word,
                        "components": width}
        pa_word += stride
    return result


def light_sail_parameters(fragment):
    program = bytes.fromhex(fragment["instructions"])
    # The optional EnvTex conversion moves this eight-instruction sequence by
    # one slot. The scalar reciprocals are computed in the secondary program.
    if not any(sha256(program[pc * 8:(pc + 8) * 8]).hexdigest() == SAIL_PROJECTION_SHA256 for pc in (5, 6)):
        raise ValueError("unrecognized LightSail projection instructions")
    if sha256(bytes.fromhex(fragment["secondary_instructions"])).hexdigest() != FRAGMENT_SECONDARY_SHA256:
        raise ValueError("unrecognized LightSail secondary program")

    constants = bytes.fromhex(fragment["source_constants_hex"])
    copied = {dest: struct.unpack_from(">f", constants, 4 * src)[0]
              for src, src_shift, dest, dest_shift, mode in fragment["constant_copy_records"]
              if (src_shift, dest_shift, mode) == (0, 0, 0)}
    return {"distance": copied[9], "scale": copied[10], "x_offset": copied[11],
            "x_extent": copied[25], "y_extent": copied[26]}


def project_light_sail(varying, distance, scale, x_offset, x_extent, y_extent):
    x, y, z, w = varying
    perspective = (distance - w) / z
    return [(x * perspective * scale - x_offset) / x_extent + 0.5,
            y * perspective * scale / y_extent + 0.25]


def verify_capture(capture):
    if capture["sha256"] != SHADER_SHA256:
        raise ValueError("expected the F90 factory CARPAINT1 fragment shader")

    instructions = bytes.fromhex(capture["instructions"])
    word_count = capture["instruction_count"]
    if len(instructions) != word_count * 8 or word_count < RGB_TAIL_WORDS:
        raise ValueError("inconsistent capture instruction count")

    tail_start = word_count - RGB_TAIL_WORDS
    if sha256(instructions[tail_start * 8:]).hexdigest() != RGB_TAIL_SHA256:
        raise ValueError("unrecognized CARPAINT1 RGB instruction tail")

    # The finalized structure starts at the primary program address minus 0xa4.
    # Its table at 0x5c enumerates sampler slots and texture-state registers.
    finalized = bytes.fromhex(capture["finalized"])
    count, _, pointer = struct.unpack_from("<HHI", finalized, 0x5C)
    base = struct.unpack_from("<I", finalized, 0x10)[0] - 0xA4
    offset = pointer - base
    if count != len(TEXTURE_STATE_REGISTERS) or not 0 <= offset <= len(finalized) - 12 * count:
        raise ValueError("unexpected CARPAINT1 sampler table")
    slots = tuple(struct.unpack_from("<II", finalized, offset + 12 * i) for i in range(count))
    if slots != TEXTURE_STATE_REGISTERS:
        raise ValueError("unexpected CARPAINT1 sampler-state assignment")
    return tail_start


def evaluate_rgb(diffuse_red, env_rgb, sail_rgba, sail_weight, reflection_scale, shade_rgb, output_scale):
    # Register def-use trace, numbered from the all-RGBA8 control program.
    # pc21-29: I0.rgb is the environment/light-sail blend. The VLOG/VEXP
    # pair on each sail color simplifies to abs() for finite inputs.
    env_weight = 1.0 - sail_rgba[3]
    reflected = [
        env * env_weight + abs(sail) * sail_weight
        for env, sail in zip(env_rgb, sail_rgba[:3], strict=True)
    ]

    # pc30-32: square the blend, scale by PA2.w, add PA4.xyz, then
    # scale by PA0.z. These are F16 views of the primary attributes.
    combined = [
        (value * value * reflection_scale + shade) * output_scale
        for value, shade in zip(reflected, shade_rgb, strict=True)
    ]

    # pc33-39: reciprocal of reciprocal square root, then multiply by the
    # diffuse red sample. pc40 packs a separate RGBA output.
    rgb = [math.sqrt(value) * diffuse_red for value in combined]
    return {"environment_weight": env_weight, "reflection_rgb": reflected,
            "before_sqrt_rgb": combined, "rgb_before_pack": rgb}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("captures", nargs="+", type=Path, help="native-finalizer capture JSON files")
    parser.add_argument("--vertex-capture", type=Path, help="report linkage from a matching vertex capture")
    parser.add_argument("--light-sail-varying", type=float, nargs=4, metavar=("X", "Y", "Z", "W"),
                        help="evaluate projected UV for an interpolated v_LightSailR")
    parser.add_argument("--diffuse-red", type=float)
    parser.add_argument("--env-rgb", type=float, nargs=3)
    parser.add_argument("--sail-rgba", type=float, nargs=4)
    parser.add_argument("--sail-weight", type=float,
                        help="post-weight F32 value at PA0.x")
    parser.add_argument("--reflection-scale", type=float, help="interpolated v_Refl.w")
    parser.add_argument("--shade-rgb", type=float, nargs=3, help="interpolated v_BaseShade")
    parser.add_argument("--output-scale", type=float, help="interpolated mesh a_Color.r")
    args = parser.parse_args()
    rgb_inputs = (args.diffuse_red, args.env_rgb, args.sail_rgba, args.sail_weight,
                  args.reflection_scale, args.shade_rgb, args.output_scale)
    if any(value is not None for value in rgb_inputs) and any(value is None for value in rgb_inputs):
        parser.error("RGB evaluation requires all seven RGB input options")
    try:
        vertex = json.loads(args.vertex_capture.read_bytes()) if args.vertex_capture else None
        result = {"captures": {}}
        for path in args.captures:
            fragment = json.loads(path.read_bytes())
            evidence = {"rgb_tail_start_pc": verify_capture(fragment)}
            result["captures"][str(path)] = evidence
            if vertex is not None:
                evidence["varyings"] = verify_linkage(vertex, fragment)
                # Vertex pc7 copies a_TextureCoordinate.xy. pc31 reads the
                # same F32 pair twice and packs x/w -> a_Color.rg.
                evidence["paint_inputs"] = {
                    "diffuse_uv": "varCoordUVColRG.xy <- a_TextureCoordinate.xy",
                    "base_scale": "varCoordUVColRG.z <- a_Color.r",
                    "environment_uv": "v_Refl.xy",
                    "reflection_scale": "v_Refl.w",
                    "base_shade_rgb": "v_BaseShade.xyz",
                    "light_sail_projection_input": "v_LightSailR.xyzw",
                }
            if vertex is not None or args.light_sail_varying is not None:
                params = light_sail_parameters(fragment)
                evidence["light_sail_projection"] = params
                if args.light_sail_varying is not None:
                    evidence["light_sail_uv"] = project_light_sail(args.light_sail_varying, **params)
        if args.diffuse_red is not None:
            result.update(evaluate_rgb(*rgb_inputs))
        report = json.dumps(result, indent=2, allow_nan=False)
    except (KeyError, OSError, ValueError, ZeroDivisionError, struct.error) as exc:
        parser.error(str(exc))
    print(report)


if __name__ == "__main__":
    main()

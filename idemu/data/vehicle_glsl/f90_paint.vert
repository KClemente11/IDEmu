#version 120
attribute vec3 a_Position;
attribute vec3 a_Normal;
attribute vec2 a_TextureCoordinate;
attribute vec4 a_Color;
uniform mat4 u_MVPMatrix;
uniform mat4 u_MMatrix;
uniform vec3 u_CameraWorldPosition;
uniform vec3 LightADir;
uniform vec3 LightBDirUP;
uniform vec3 diffColor;
uniform vec3 specColor;

varying vec4 varCoordUVColRG;
varying vec4 v_Refl;
varying vec3 v_BaseShade;
varying vec4 v_LightSailR;

vec3 unitVector(vec3 v) {
    return v * inversesqrt(max(dot(v, v), 0.000001));
}

void main() {
    vec4 position = vec4(a_Position, 1.0);
    gl_Position = u_MVPMatrix * position;
    varCoordUVColRG = vec4(a_TextureCoordinate, a_Color.rg);

    // Approximate the unresolved factory vertex lighting and reflection varyings.
    vec3 normal = unitVector(mat3(u_MMatrix) * a_Normal);
    vec3 worldPosition = (u_MMatrix * position).xyz;
    vec3 eye = unitVector(u_CameraWorldPosition - worldPosition);
    vec3 reflected = reflect(-eye, normal);
    float facing = clamp(dot(normal, eye), 0.0, 1.0);
    float direct = max(dot(normal, unitVector(LightADir)), 0.0);
    float fill = max(dot(normal, unitVector(LightBDirUP)), 0.0);
    v_BaseShade = max(diffColor, vec3(0.0)) + vec3(0.065 + 0.12 * direct + 0.065 * fill);
    v_Refl = vec4(LightBDirUP.y, 0.5 - 0.5 * reflected.z, facing,
                  (0.155 + 0.845 * pow(1.0 - facing, 2.0)) * 0.35);
    v_LightSailR = vec4(reflected.xyz, worldPosition.z);
    v_BaseShade += 0.015 * max(specColor, vec3(0.0)) * fill;
}

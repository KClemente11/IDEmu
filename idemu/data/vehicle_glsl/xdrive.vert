attribute vec3 a_Position;
attribute vec3 a_Normal;
attribute vec4 a_Color;
uniform mat4 u_MVPMatrix;
uniform mat4 u_MMatrix;
uniform float u_Opacity;

varying vec3 surfaceNormal;
varying vec3 surfacePosition;
varying float surfaceOpacity;

#ifdef XDRIVE_RING
attribute vec2 a_TextureCoordinate;
attribute vec3 a_Tangent;
attribute vec3 a_Binormal;
varying vec2 ringUV;
varying vec3 ringTangent;
varying vec3 ringBinormal;
#endif

void main() {
    vec4 position = vec4(a_Position, 1.0);
    gl_Position = u_MVPMatrix * position;
    surfacePosition = (u_MMatrix * position).xyz;
    surfaceNormal = mat3(u_MMatrix) * a_Normal;
    surfaceOpacity = a_Color.r * u_Opacity;

#ifdef XDRIVE_RING
    ringUV = a_TextureCoordinate;
    ringTangent = mat3(u_MMatrix) * a_Tangent;
    ringBinormal = mat3(u_MMatrix) * a_Binormal;
#endif
}

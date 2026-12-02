#ifdef COMPOSITE
attribute vec2 a_TextureCoordinate;
uniform vec4 u_rectangle;
uniform vec4 u_rectangleSrc;
varying vec2 vehicleUV;

void main() {
    vec2 corner = a_TextureCoordinate;
    // HmiMain3D supplies origin and extent in clip space and texture space.
    gl_Position = vec4(u_rectangle.xy + corner * u_rectangle.zw, 0.0, 1.0);
    vehicleUV = u_rectangleSrc.xy + corner * u_rectangleSrc.zw;
}
#else
attribute vec3 a_Position;
uniform mat4 u_MVPMatrix;

#if defined(GROUND) || defined(BADGE) || defined(GROUND_LAMP)
attribute vec2 a_TextureCoordinate;
varying vec2 vehicleUV;

void main() {
    gl_Position = u_MVPMatrix * vec4(a_Position, 1.0);
    vehicleUV = a_TextureCoordinate;
}
#else
attribute vec3 a_Normal;
attribute vec2 a_TextureCoordinate;
uniform mat4 u_MMatrix;
uniform vec3 u_CameraWorldPosition;
uniform vec3 HighlightColor;
uniform float Highlight;
uniform float colorize;
uniform float u_Opacity;
uniform float LightCold;
uniform float LightWarm;
uniform float LightOn;
uniform vec3 u_ColdColor;
uniform vec3 u_WarmColor;

varying vec2 vehicleUV;
varying vec3 vehicleNormal;
varying vec3 vehicleEye;
varying vec3 vehicleBase;
varying vec3 vehicleHighlight;
varying float vehicleReflection;
varying float vehicleOpacity;

void main() {
    vec4 position = vec4(a_Position, 1.0);
    gl_Position = u_MVPMatrix * position;
    vehicleUV = a_TextureCoordinate;
    vehicleNormal = mat3(u_MMatrix) * a_Normal;
    vehicleEye = u_CameraWorldPosition - (u_MMatrix * position).xyz;
    vehicleHighlight = HighlightColor * clamp(Highlight, 0.0, 1.0)
                                      * clamp(colorize, 0.0, 1.0);
    vehicleOpacity = 1.0;

#if defined(BODY) || defined(PAINT_TRIM)
    vehicleBase = vec3(0.37, 0.38, 0.39);
    vehicleReflection = 0.12;
#elif defined(CHROME)
    vehicleBase = vec3(0.25, 0.26, 0.27);
    vehicleReflection = 0.57;
#elif defined(RIM)
    vehicleBase = vec3(0.29, 0.30, 0.31);
    vehicleReflection = 0.32;
#elif defined(TIRE)
    vehicleBase = vec3(0.070, 0.073, 0.078);
    vehicleReflection = 0.06;
#elif defined(BRAKE)
    vehicleBase = vec3(0.22, 0.23, 0.24);
    vehicleReflection = 0.14;
#elif defined(PLASTIC)
    vehicleBase = vec3(0.085, 0.089, 0.095);
    vehicleReflection = 0.0;
#elif defined(FILLER)
    vehicleBase = vec3(0.050, 0.052, 0.057);
    vehicleReflection = 0.0;
#elif defined(REAR_LAMP)
    vehicleBase = vec3(0.23, 0.030, 0.028);
    vehicleReflection = 0.0;
#else
    vehicleBase = vec3(0.075, 0.093, 0.107);
    vehicleReflection = 0.35;
#if defined(GLASS_OPACITY) || defined(GLASS_LAMP)
    vehicleOpacity = clamp(u_Opacity, 0.0, 1.0);
#endif
#ifdef GLASS_LAMP
    vehicleBase = vec3(0.22, 0.24, 0.25);
    vehicleHighlight = LightOn * (LightCold * u_ColdColor + LightWarm * u_WarmColor);
#endif
#endif
}
#endif
#endif

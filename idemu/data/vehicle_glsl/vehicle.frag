#if defined(COMPOSITE)
uniform sampler2D tex0;
uniform float opacity;
varying vec2 vehicleUV;

void main() {
    vec4 car = texture2D(tex0, vehicleUV);
    gl_FragColor = vec4(car.rgb, car.a * clamp(opacity, 0.0, 1.0));
}
#elif defined(BADGE)
uniform sampler2D DiffuseTex;
varying vec2 vehicleUV;

void main() {
    vec4 mask = texture2D(DiffuseTex, vehicleUV);
    vec3 silver = vec3(0.74);
    vec3 blue = vec3(0.035, 0.31, 0.61);
    vec3 white = vec3(0.87);
    float coverage = clamp(mask.r + mask.g + mask.b, 0.0, 1.0);
    vec3 color = vec3(0.023) * (1.0 - coverage) + mask.r * silver
               + mask.g * blue + mask.b * white;
    gl_FragColor = vec4(color, mask.a);
}
#elif defined(GROUND)
uniform sampler2D tex0;
uniform float u_Opacity;
varying vec2 vehicleUV;

void main() {
    vec4 mask = texture2D(tex0, vehicleUV);
    gl_FragColor = vec4(0.0, 0.0, 0.0, mask.a * clamp(u_Opacity, 0.0, 1.0));
}
#elif defined(GROUND_FRONT) || defined(GROUND_REAR)
uniform sampler2D Sampler;
uniform float LightOn;
#ifdef GROUND_FRONT
uniform float LightOnEco;
#endif
varying vec2 vehicleUV;

void main() {
    // The ground-light meshes add RGB to the scene without changing its alpha.
    float mask = texture2D(Sampler, vehicleUV).r;
#ifdef GROUND_FRONT
    vec3 tint = vec3(1.5 * LightOn) - vec3(0.40, 0.25, 0.10) * LightOnEco;
    vec3 beam = abs(mask * tint);
    vec3 light = beam * beam;
#else
    vec3 light = vec3(0.30 * abs(mask) * LightOn, 0.0, 0.0);
#endif
    gl_FragColor = vec4(clamp(light, 0.0, 1.0), 0.0);
}
#else
uniform sampler2D EnvTex;
uniform sampler2D DiffuseTex;
varying vec2 vehicleUV;
varying vec3 vehicleNormal;
varying vec3 vehicleEye;
varying vec3 vehicleBase;
varying vec3 vehicleHighlight;
varying float vehicleReflection;
varying float vehicleOpacity;

vec3 unitVector(vec3 v) {
    return v * inversesqrt(max(dot(v, v), 0.000001));
}

void main() {
    vec3 normal = unitVector(vehicleNormal);
    vec3 eye = unitVector(vehicleEye);
    vec3 reflection = reflect(-eye, normal);
    // The narrow automotive lookup textures vary primarily with elevation.
    float azimuth = dot(reflection.xz, reflection.xz) > 0.000001
        ? atan(reflection.z, reflection.x) : 0.0;
    vec2 reflectionUV = vec2(0.5 + azimuth / 6.2831853,
                             0.5 + asin(clamp(reflection.y, -1.0, 1.0)) / 3.1415927);
    float diffuse = max(dot(normal, vec3(-0.4056, 0.8111, 0.4225)), 0.0);
    float grazing = pow(1.0 - clamp(dot(normal, eye), 0.0, 1.0), 5.0);
    float occlusion = 1.0;
#ifdef BODY
    occlusion = mix(0.42, 1.0, texture2D(DiffuseTex, vehicleUV).r);
#elif defined(TIRE)
    occlusion = mix(0.55, 1.0, texture2D(DiffuseTex, vehicleUV).r);
#endif
    vec3 color = vehicleBase * (0.65 + 0.48 * diffuse) * occlusion;
#if defined(BODY) || defined(REFLECTIVE) || defined(GLASS_ENV) || defined(TIRE)
    vec3 environment = texture2D(EnvTex, reflectionUV).rgb;
    float reflectionWeight = vehicleReflection * (0.45 + 0.55 * grazing);
    color = mix(color, environment * occlusion, reflectionWeight);
#endif
    // BMW M glass 4 uses the same fragment payload as opaque filler.
    float alpha = vehicleOpacity;
#if defined(GLASS) || defined(GLASS_ENV)
    alpha = vehicleOpacity * (0.70 + 0.30 * grazing);
#endif
    gl_FragColor = vec4(color + vehicleHighlight, alpha);
}
#endif

uniform sampler2D EnvTex;
uniform vec3 u_CameraWorldPosition;
uniform vec3 LightADir;
varying vec3 surfaceNormal;
varying vec3 surfacePosition;
varying float surfaceOpacity;

#ifdef XDRIVE_RING
uniform sampler2D NormalTex;
uniform vec3 LightBDirDOWN;
uniform vec3 specColor;
uniform float Glossiness_Spec;
varying vec2 ringUV;
varying vec3 ringTangent;
varying vec3 ringBinormal;
#else
uniform vec3 diffColor;
#endif

vec3 unitVector(vec3 v) {
    return v * inversesqrt(max(dot(v, v), 0.000001));
}

#ifdef XDRIVE_RING
float specular(vec3 normal, vec3 eye, vec3 light) {
    vec3 halfway = unitVector(eye + unitVector(light));
    return pow(max(dot(normal, halfway), 0.0), max(Glossiness_Spec, 1.0));
}
#endif

void main() {
    vec3 eye = unitVector(u_CameraWorldPosition - surfacePosition);
    vec3 normal = unitVector(surfaceNormal);
#ifdef XDRIVE_RING
    vec3 detail = texture2D(NormalTex, ringUV).xyz * 2.0 - 1.0;
    normal = unitVector(mat3(unitVector(ringTangent), unitVector(ringBinormal), normal) * detail);
#endif

    // EnvTex is a narrow reflection lookup. NormalTex contains directions.
    vec3 reflection = reflect(-eye, normal);
    vec3 environment = texture2D(EnvTex, vec2(0.5, 0.5 - 0.5 * reflection.z)).rgb;
    float grazing = 1.0 - clamp(dot(normal, eye), 0.0, 1.0);
    float reflectionWeight = 0.155188 + 0.844812 * grazing * grazing;
    vec3 lighting = environment * environment * reflectionWeight;

#ifdef XDRIVE_RING
    lighting += specColor * (specular(normal, eye, LightADir) +
                             specular(normal, eye, LightBDirDOWN));
#else
    lighting += diffColor * max(dot(normal, unitVector(LightADir)), 0.0);
#endif
    gl_FragColor = vec4(sqrt(max(lighting, vec3(0.0))), surfaceOpacity);
}

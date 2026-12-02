#version 120
uniform sampler2D DiffuseTex;
uniform sampler2D EnvTex;
uniform sampler2D LightSailTex;

varying vec4 varCoordUVColRG;
varying vec4 v_Refl;
varying vec3 v_BaseShade;
varying vec4 v_LightSailR;

void main() {
    // Recovered factory projection from the LightSail interpolant.
    float z = v_LightSailR.z;
    float safeZ = abs(z) < 0.0001 ? (z < 0.0 ? -0.0001 : 0.0001) : z;
    float perspective = 0.00065 * (213.5 - v_LightSailR.w) / safeZ;
    vec2 sailUV = (v_LightSailR.xy * perspective - vec2(0.51, 0.0))
                  / vec2(2.375, 1.88) + vec2(0.5, 0.25);
    vec4 sail = texture2D(LightSailTex, sailUV);
    vec3 environment = texture2D(EnvTex, v_Refl.xy).rgb;
    float diffuse = texture2D(DiffuseTex, varCoordUVColRG.xy).r;

    // Approximate the unresolved factory sail gate. The RGB composition below
    // follows the captured instruction sequence before its final byte pack.
    float sailWeight = 2.25 * (1.0 - v_Refl.z);
    vec3 reflection = environment * (1.0 - sail.a) + abs(sail.rgb) * sailWeight;
    vec3 squaredColor = (reflection * reflection * v_Refl.w + v_BaseShade) * varCoordUVColRG.z;
    gl_FragColor = vec4(sqrt(max(squaredColor, vec3(0.0))) * diffuse, 1.0);
}

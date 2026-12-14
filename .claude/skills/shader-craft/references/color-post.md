# Color, tonemapping & post

## Gamma / color space
- Linear for all light/blend/blur math. Assume gamma 2.2 (2.0/2.4 displays exist; expose as setting). [gamma]
  ```glsl
  vec3 gamma_decode(vec3 c){ return pow(c, vec3(2.2)); }
  vec3 gamma_encode(vec3 l){ return pow(l, vec3(1.0/2.2)); }
  ```
- Exact sRGB when precision matters (differs mostly in darks/upper mids): [gamma]
  ```glsl
  vec3 SRGB_decode(vec3 c){ return mix(c/12.92, pow((c+0.055)/1.055, vec3(2.4)), step(0.04045, c)); }
  vec3 SRGB_encode(vec3 l){ return mix(12.92*l, 1.055*pow(l, vec3(1.0/2.4))-0.055, step(0.0031308, l)); }
  ```
- Gamma-2 shortcut in sample loops: `sum += c*c*w; out = sqrt(sum/wsum)`. Clamp before the sqrt when chaining. [gm-shaders-mini-chromatic-aberration][combiningshaders]
- Photos/textures are gamma-encoded even though sensors are linear. Gamma ≠ brightness: black/white fixed, mids move. [gamma]
- Avoid inverse trig in hot paths. [gamma]

## Tonemapping & HDR
- Tonemap anything that can exceed 1. Clipping per channel shifts hue and kills the brightness gradient. [tonemaps]
  ```glsl
  vec3 aces(vec3 x){ return (x*(2.51*x+0.03))/(x*(2.43*x+0.59)+0.14); }           // punchy, darker
  vec3 hable(vec3 x){ x*=16.; const float A=.15,B=.5,C=.1,D=.2,E=.02,F=.3;           // soft roll to white
    return ((x*(A*x+C*B)+D*E)/(x*(A*x+B)+D*F))-E/F; }
  vec3 unreal3(vec3 x){ return x/(x+0.155)*1.019; }   // brightest; gamma 2.2 BAKED IN — skip sRGB encode
  vec3 tanh_tm(vec3 x){ x=clamp(x,-40.,40.); return -1.+2./(1.+exp(-2.*x)); }      // tanh polyfill (ES1.0 lacks tanh)
  ```
- `tanh` for huge accumulated glow: `tanh(col*k)` with small k (e.g. `/1e4`, `*0.002`). [decoding-phosphor][volumetric]
- Multipass HDR (bloom, deferred lights, many additive lights): `rgba16float` intermediates, tonemap once. Single-pass HDR (e.g. `1/length(uv-.5)` sun) needs no float target — just tonemap and guard the divide. [tonemaps][mini-formats]
- Physical falloff is 1/d²; after gamma 2.2, ≈1/d. [gm-shaders-mini-lights]

## OKLab / perceptual color
- Mix/pick colors in OKLab for perceptual evenness; input must be **linear** RGB. L 0..1, a/b ±0.5. [oklab]
  ```glsl
  // linear -> oklab
  const mat3 im1 = mat3(0.4121656120,0.2118591070,0.0883097947, 0.5362752080,0.6807189584,0.2818474174, 0.0514575653,0.1074065790,0.6302613616);
  const mat3 im2 = mat3(0.2104542553,1.9779984951,0.0259040371, 0.7936177850,-2.4285922050,0.7827717662, -0.0040720468,0.4505937099,-0.8086757660);
  vec3 lms = im1*lin; lab = im2*(sign(lms)*pow(abs(lms), vec3(1./3.)));
  // oklab -> linear
  const mat3 m1 = mat3(1,1,1, 0.396337777,-0.105561346,-0.089484178, 0.215803757,-0.063854173,-1.291485548);
  const mat3 m2 = mat3(4.076724529,-1.268143773,-0.004111989, -3.307216883,2.609332323,-0.703476310, 0.230759054,-0.341134429,1.706862569);
  vec3 lms = m1*lab; lin = m2*(lms*lms*lms);
  ```
- iq's `oklab_mix`: cube-root LMS of both (`im1`), mix, `lms *= 1.+.2*a*(1.-a)` (mid gain), back with `m2*(lms*lms*lms)`. [oklab]
- Prefer OKHSV/OKHSL over HSV/HSL (non-constant lightness). Use OKLab for palette quantization and colorblind checks. [oklab]
- `pow` of negatives is undefined → `sign(x)*pow(abs(x),e)`. [oklab]

## Color tricks
- Saturation: `mix(vec3(dot(c, vec3(.2126,.7152,.0722))), c, SAT)` (>1 boosts, <0 inverts). Rec.601 `(.299,.587,.114)` also used. [func-mix]
- Brightness+contrast: `mix(vec3(BRIGHT), c, CONTRAST)`; vec3 for per-channel. [func-mix]
- `mix` extrapolates outside [0,1]. Remap: `(x-a)/(b-a)*(d-c)+c`; exact pixel-center 0..1: `(fc-.5)/(res-1.)`. [func-mix][imagination]
- Unbounded smoothstep: `mix(a,b, tanh(x*SPREAD)*.5+.5)`. [func-tanh]
- Per-channel falloff via exponents: r=sqrt(x), g=x, b=x² → natural tint. Square final color = darker/vibrant; sqrt = softer. [imagination][design-choices]
- Cheap grade: `tex*vec4(.5,.8,1.3,1)`, `pow(tex*r, vec4(1.5,1.2,1,1))`. [creative-code]
- Cosine palettes: `.5+.5*cos(hue+vec3(0,.5,1))`, `(6,1,2)`, `(0,2,4)` rainbow, `(0,1,3)`. [design-choices]

## Blend modes
- Shader blend: read dst as a texture (screen UV = `clip.xy*.5+.5`). [mini-blendmodes]
  ```glsl
  darken = min(src,dst);  screen = 1.-(1.-src)*(1.-dst);
  soft = mix(2.*src*dst, 1.-(2.-2.*src)*(1.-dst), step(.5, src));
  ```
  Set alpha explicitly — don't let the formula blend it. More modes: jamieowen/glsl-blend.
- Correct "over" alpha: `s=min(top.a+bottom.a,1.); mix(bottom, vec4(top.rgb,s), top.a)` (naive mix gives 0.75 for opaque+half). [math1]
- Light buffer: clear to ambient, add lights (or max), multiply onto scene. Avoid subtractive "darkness minus light" (breaks coloured lights). [gm-shaders-mini-lights][mini-formats]
- Screen-blend a large coloured gradient over a desaturated scene for mood; depth gradient = fog. [design-choices]

## Bloom
- Threshold → blur → add. Never bloom the whole image (haze). Best: render emitters to a bloom buffer. Auto: `smoothstep(0.6, 0.8, luma)`. [gm-shaders-mini-bloom]
- Several 3×3 passes with growing step (`texel*passIndex`), each added (darkened to control total), beats one Gaussian: better falloff, cheaper. Weight early passes more for a tighter core. [gm-shaders-mini-bloom]
- Source bug: article divides 9 taps by 25 — use 9 (or treat as intentional darkening).
- Dual-Kawase incompatible with this layering; plain Kawase fine. Float target for multipass. Use glow to lead the eye. [gm-shaders-mini-bloom][visdev]

## Blur
- Weighted average ÷ weight sum. Taps grow N²; keep ≤ ~25/pass, more passes instead (mobile/Switch sensitive). [blur-philosophy]
- Gaussian > box (box gives boxy edges; 2–3 box passes ≈ Gaussian). `0.3989423*exp(-.5*dot(x,x)/(s*s))/s`, sigma 5–8. [blur-philosophy]
- Precompute weights, use symmetry. Sigma 5, 9 taps normalized: `.080497596,.078903637,.074308647,.067237244,.058453252,.048824260,.039182387,.030211641,.022381334` (center once with w[0], ±x with w[x]). [blur-philosophy]
- Separable: 17+17 instead of 289. [blur-philosophy]
- Bilinear trick: 4 taps at ±0.5 texel = 3×3 with weights 4:2:1; ±sqrt(.5) ≈ equal weights. Recurse for wider. [blur2]
  ```glsl
  const vec2 o = vec2(-.5,.5);
  c = .25*(texture(t,uv+o.xx*tx)+texture(t,uv+o.yx*tx)+texture(t,uv+o.xy*tx)+texture(t,uv+o.yy*tx));
  ```
- Downsample / powers of 2; Dual-Kawase ≈ +2 passes per radius doubling. Two ping-pong targets suffice. Handle edges (clamp/wrap/padding). Hoist trig out of tap loops. [blur-philosophy]
- Radial/zoom blur & god rays: `for(i<1.;i+=.05) col += texture(t, mix(uv, center, i*.2))*.05;` [func-mix]
- One-pass options: golden-angle disk (1PassBlur), mip bias, bokeh. Rectangle with n arbitrary taps: `vec2(i/n, fract(i*PHI))*size`. [combiningshaders][phi]

## Dither & banding
- Quantize `floor(c*N+.5)/N`; dither by replacing .5 with a per-pixel threshold. [gm-shaders-mini-dither]
- Bayer: bake into a tiny repeating POT texture (`texture(bayer, pixel/SIZE).r`). White noise = grungy. **Blue noise** (precomputed, momentsingraphics.de) = best. [gm-shaders-mini-dither]
- Use dither to hide undersampling (soft shadows, volumetrics, DoF, motion blur); animate + blend with previous frame for raytracing. [gm-shaders-mini-dither]
- Banding in multipass bloom/blur ⇒ needs float targets. [mini-formats]

## Chromatic aberration
- Basic: R at -OFFSET, B at +OFFSET (~0.01). Smooth: N even taps (10–20) along offset, spectral weights, gamma-2 accumulate: [gm-shaders-mini-chromatic-aberration]
  ```glsl
  for(float i=0.; i<=1.; i+=1./SAMPLES){
    vec4 w = mix(vec4(.5), vec4(i, 1.-abs(i*2.-1.), 1.-i, .5), CONTRAST); // 0..2
    vec4 c = texture(tex, uv+(i-.5)*OFFSET); sum += c*c*w; wsum += w; }
  out = sqrt(sum/wsum);
  ```
  Radial: `mix(uv, vec2(.5), (i-.5)*OFFSET)`. Twist: `uv + vec2(uv.y-.5, .5-uv.x)*ratio*ratio*(i-.5)*OFFSET`.
- Raise weight contrast rather than spread (more colour, less blur). Chromatic motion: R=current gray, G/B from previous frame. Always offer a disable setting; use with intent. [gm-shaders-mini-chromatic-aberration]

## CRT
```glsl
vec2 coord = pixel/MASK_SIZE, sub = coord*vec2(3,1);
vec2 cellOff = vec2(0, fract(floor(coord.x)*.5));
float ind = mod(floor(sub.x), 3.);
vec3 mask = vec3(ind==0., ind==1., ind==2.)*3.;          // x3 keeps brightness
vec2 cuv = fract(sub+cellOff)*2.-1.; vec2 b = 1.-cuv*cuv*BORDER; mask *= b.x*b.y;
```
- Pixelate to cells: `floor(coord+cellOff)*MASK_SIZE/res`. CA: shift green only. Curvature before pixel coords: `uv=uv*2.-1.; uv *= 1.+(dot(uv,uv)-1.)*K` (K 0–.1). Vignette `e=max(1.-uv*uv,0.); c*=pow(e.x*e.y,.4)`. Pulse `1.+.03*cos(px.x/60.+t*20.)`. Finish with subtle bloom. [gm-shaders-mini-crt]

## Formats, MRT, combining passes
- Smallest format that fits: `rgba8unorm` default; `r8/rg8` (JFA needs only xy); `rgba16float` HDR/bloom/lighting/depth; `rgba32float` sims/precise depth only. [mini-formats]
- MRT (≤4 outputs, one draw): G-buffers, custom depth, object IDs for outlines. Shares vertices/view; `discard` kills all targets; can be slower on low-end/WebGL1. [mrt]
- Disable depth on 2D targets (~½ memory). [mrt]
- Merging two shaders: check cost, sample multiplication (8×32=256), coordinate spaces, filtering, wrap/bounds, blend state, uniform limits, varyings. Make each a `vec4 fx(vec2 uv)` and substitute the inner fetch. Visual order (desaturate before CA) can trump speed. [combiningshaders]

## Art direction
- Composition: balanced/centred focus or clearly intentional imbalance; keep fast/complex objects in frame; rule of thirds for organic. [design-choices]
- Full value range (histogram; highlights capped at 195/255 ⇒ ~30% boost). Strong contrast, deep shadows. [design-choices][visdev]
- 2–3 colour palettes; saturation = energy, temperature = mood; grayscale for industrial. Large-scale hue/saturation gradient adds character. [visdev][design-choices]
- Detail at multiple scales; consistent detail distribution (soft textured backgrounds, crisper interactables); don't mix pixel scales. [visdev][design-choices]
- Lighting with intent (warm/cold, soft blue vs hard dark shadows), outlines on interactables, vignette/fog for focus. [visdev]
- Motion: test ±50% speed; most animate too fast. Layer time scales (slow colour drift, faster shapes). [design-choices]

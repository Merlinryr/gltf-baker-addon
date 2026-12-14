# Noise, anti-aliasing, mipmaps & textures

## Hashes
```glsl
float hash1(vec2 p){ return fract(sin(p.x*.129898 + p.y*.78233)*43758.5453); }
vec2  hash2(vec2 p){ return fract(sin(p*mat2(.129898,.78233,.81314,.15926))*43758.5453); }
vec2  hash2n(vec2 p){ return normalize(hash2(p)-.5); }   // random unit vector
```
- Irregular, distinct per-axis multipliers; round numbers or simple ratios (1:2) show patterns. [gm-shaders-mini-noise-1437243]
- Sine hashes need `highp`; they break at low precision (mobile). Integer-bit hashes (GLSL 3+/WGSL) are faster and consistent. [limits]

## Value / Perlin / Worley / Voronoi / Simplex
- **Value:** `cell=floor(p); sub=p-cell;` hash 4 corners, mix with `cube = sub*sub*(3.-2.*sub)`. Cost 2^N corners (3D: 8 + 7 mixes). (Article's step-by-step mixes with `sub`: typo.) [gm-shaders-mini-noise-1437243]
- **Perlin:** dot random unit gradients with corner offsets, quintic blend, remap: [gm-shaders-mini-noise-1437243]
  ```glsl
  float g00 = dot(hash2n(cell+off.xx), off.xx-sub);   // ...g10,g01,g11
  vec2 q = sub*sub*sub*(10.+sub*(-15.+6.*sub));
  return mix(mix(g00,g10,q.x), mix(g01,g11,q.x), q.y)*.7+.5;   // ±√2 → 0..1
  ```
- **Worley:** min distance to hashed points over 3×3 neighbours (never only own cell → seams). Cost 3^N (9/27/81). **Voronoi:** keep nearest cell id, return `hash1(id)`. [noise2][chaos]
- **Simplex** (N+1 taps vs 2^N; worth it in 3D/4D, maybe not 2D): [noise3]
  ```glsl
  #define F .366025403784   // (sqrt(N+1)-1)/N
  #define G .211324865405   // (1-1/sqrt(N+1))/N
  vec2 s=p+F*(p.x+p.y), cell=floor(s), sub=s-cell, end = sub.x>sub.y ? vec2(1,0) : vec2(0,1);
  vec2 p0=cell-p-G*(cell.x+cell.y), p1=p0+end-G, p2=p0+1.-2.*G;   // (equivalent to article's form)
  vec3 w=max(.5-vec3(dot(p0,p0),dot(p1,p1),dot(p2,p2)),0.); w*=w*w*w;
  // g.i = dot(hash2(corner_i)*2.-1., p_i);  return .5+dot(g,w)*32.;
  ```
- **Procedural vs baked:** functions = unlimited range, animatable, any dimension, low VRAM, but costly (fractal), GPU-variant, rare artifacts. Textures = cheap for complex noise, consistent, editable, but hard to animate, VRAM, must tile, blocky hardware interpolation. [noise3]
- **Tileable:** square grid, wrap corners `mod(cell+off, period)`; no simplex, no octave rotation — for octaves use `p = p.yx*2.+9.; period *= 2.`. Sample with repeat on. [noise3]

## Cheap alternatives
- **Dot noise** (aperiodic gyroid, no hash/interp; range ±3; great for volumetrics, clouds, organic shapes; layer for large scenes; avoid big flat planes): [dot-noise]
  ```glsl
  const mat3 GOLD = mat3(-.571464913,.814921382,.096597072, -.278044873,-.303026659,.911518454, .772087367,.494042493,.399753815);
  float dot_noise(vec3 p){ return dot(cos(GOLD*p), sin(1.618033988*p*GOLD)); }
  ```
  Base gyroid `dot(cos(p), sin(p.yzx))` repeats every TAU; PHI frequency + golden rotation break that.
- **Turbulence** (fluid/smoke/fire without a sim): [turbulence]
  ```glsl
  float f=2.; mat2 r=mat2(.6,-.8,.8,.6);
  for(float i=0.;i<10.;i++){ pos += .7*r[0]*sin(f*(pos*r).y + .3*t + i)/f; r*=mat2(.6,-.8,.8,.6); f*=1.4; }
  ```
  8–10 passes; amp ÷ freq; avoid 45°/90° rotations. Fire: scroll up, compress x/stretch y at base, relax upward. Compact: `for(d=1.;d++<9.;) a += sin(a*d+t).yzx/d;` [decoding-phosphor]
- **Efficient chaos** (replaces Worley scattering, O(layers)): [chaos]
  ```glsl
  for(float i=.5/L; i<1.; i+=1./L){
    c *= mat2(.22252093,-.97492791,.97492791,.22252093);       // golden-angle rotation
    vec2 p = (c + 2.618*i)/(1.+.6*i); float l = length(mod(p,2.)-1.);
    col += max(1.-l,0.)/l; }
  ```
  3–5 layers. Need stable orientation → rotate a separate `orient` matrix. 1–2 layers: warp `p += .2*sin(p.yx)`. Repetition when zoomed out → cut random holes, not more layers. Keep jittered elements off cell edges.

## Fractal (octave) noise
```glsl
for(int i=0;i<6;i++){ sum+=noise(p)*w; ws+=w; w*=.5; p*=mat2(1.6,1.2,-1.2,1.6); }
return sum/ws;   // matrix = ×2 scale + ~143° rotation; plain p*=2. looks worse
```
[noise2]

## Fractal texturing (constant texel density with depth)
```glsl
float L=log(depth), Lf=floor(L), Lr=L-Lf;
vec4 t0=texture(tex,uv/exp(Lf-1.)), t1=texture(tex,uv/exp(Lf)), t2=texture(tex,uv/exp(Lf+1.));
return (t1 + mix(t0,t2,Lr))*.5;
```
Pre-scale depth (`depth *= 1e3/res.y`). Natural surfaces only, not bricks. [gm-shaders-mini-fractal-texturing-1408552]

## Anti-aliasing
- SDF: `a = clamp((r-dist)/texel + .5, 0., 1.)` in pixel units (50% at the edge). [antialiasing]
- Non-uniform fields: [antialiasing][gm-shaders-mini-derivatives]
  ```glsl
  float aa_l1(float d){ return clamp(.5 + d/fwidth(d), 0., 1.); }
  float aa_l2(float d){ float w=length(vec2(dFdx(d),dFdy(d))); return clamp(.5 + .7*(w>0. ? d/w : d*1e7), 0., 1.); }
  ```
  L2 recommended (slightly costlier, nicer). Always guard zero width.
- Discontinuous patterns: differentiate the continuous source (`grad`, not `fract(grad)`); or rewrite continuously (checker `sin(x*PI)*sin(y*PI)`); or manual 3-eval derivatives `vec2(f(p+dx), f(p+dy)) - f(p)` (no 2×2 quad artifacts). [antialiasing]
- Avoid atan→cos/sin round-trips; work with vectors. Supersampling = brute-force fallback. Smooth from the start beats post-filtering. [antialiasing]
- **FXAA:** centre + 4 diagonal taps at ±.5 texel (linear filtering); [gm-shaders-mini-fxaa]
  ```glsl
  luma = dot(rgb, vec3(.299,.587,.114));
  dir = vec2((l01+l11)-(l00+l10), (l00+l01)-(l10+l11));
  float red = max((l00+l10+l01+l11)*(1./32.), 1./128.);
  dir = clamp(dir/(min(abs(dir.x),abs(dir.y))+red), -8., 8.)*texel;
  A = .5*(T(uv-dir/6.)+T(uv+dir/6.)); B = .5*A + .25*(T(uv-dir*.5)+T(uv+dir*.5));
  return luma(B) outside [min,max] of 5 taps ? A : B;
  ```
  Misses equal-luma edges and corners; softens.
- Wireframe/edges via `fwidth(p)`. [gm-shaders-mini-twigl]

## Derivatives
- Differences within a 2×2 quad, near free. `fwidth = abs(dFdx)+abs(dFdy)`. Coarse = one per quad; `*Fine` variants per row/column (GLSL 4.5). [gm-shaders-mini-derivatives]
- Emboss: `dFdx(gray)+.5` (great after an expensive pass). Flat normal: `normalize(cross(dFdx(p), dFdy(p)))`. [gm-shaders-mini-derivatives]
- Normal-map orientation under any UV transform: `vec4 r=vec4(dFdx(uv),dFdy(uv)); n.xy *= mat2(normalize(r.xz), -normalize(r.yw));` (y flip is GM-specific). [gm-shaders-mini-derivatives]
- Meaningless in vertex shaders.

## Mipmaps & LOD
- Each level halves to 1×1; +33% VRAM. Point mip = hard LOD steps; linear = default; anisotropic = best, costlier. Fixes moiré/flicker, usually faster. [mipmaps]
- Hardware LOD: `dx=dFdx(uv)*res; dy=dFdy(uv)*res; lod = .5*log2(max(dot(dx,dx),dot(dy,dy)));` [mipmaps]
- Bias = cheap blur/DoF/glow/soft shadows (`texture(t, uv, 1.)` = half res). Emulate absolute LOD with bias = target − computed LOD. Pad sprite borders. [mipmaps][gm-shaders-mini-interpolation-1430549]
- `fract`/`floor` UVs → 2×2 seams (jump selects tiny mip). Fix: hardware repeat, remove the discontinuity, or `textureGrad(t, fract(uv), dFdx(uv), dFdy(uv))`. [mipmaps][mistakes]

## Texels, filtering, scaling
- `texel = 1/res`; work in pixel units for distortions; `pixel = uv*res` or `gl_FragCoord.xy`. [gm-shaders-mini-texels-and-pixels-1308242]
- Texel centre: `(floor(uv/texel)+.5)*texel` (without .5 you blend 4). [gm-shaders-mini-interpolation-1430549]
- Never assume 0..1 sprite UVs (atlases, NPOT padding): normalise via a uv-rect `(c-r.xy)/r.zw`, unnormalise `c*r.zw+r.xy`; map a second texture by normalising with rect A and unnormalising with rect B. [gm-shaders-mini-two-textures-1376349]
- Nearest for pixel art, linear otherwise. Heavy magnification: hardware bilinear has only 256 steps → filter manually. [gm-shaders-mini-interpolation-1430549][mistakes]
- Straight alpha + linear filter = dark fringes → premultiplied `(one, inv_src_alpha, one, one)`. [gm-shaders-mini-interpolation-1430549]
- One-tap smooth (cubic-ish) on hardware linear: [gm-shaders-mini-interpolation-1430549]
  ```glsl
  vec2 px = floor(uv/texel-.5), f = fract(uv/texel-.5); f *= f*(3.-2.*f);
  uv = (px + f + .5)*texel;     // quintic: f*f*f*(f*(6.*f-15.)+10.)
  ```
- Scale: `uv/scale` enlarges (multiplying is the classic bug). Fill/fit centred: `cp = px - res*origin; fill = cp/min(res.x,res.y)+origin; fit = cp/max(res.x,res.y)+origin`. Order: centre → scale → aspect → UV. Test several resolutions/aspects. [gm-shaders-mini-scaling]

## Normal maps
- Encode `n*.5+.5`, decode `normalize(rgb-.5)` (tangent space). Lambert `max(dot(n,L),0.)`, L normalized toward the light. [gm-shaders-mini-normal-maps]
- Rotated sprite → inverse-rotate the normal `n.xy *= mat2(cos(a),sin(a),-sin(a),cos(a))`; stretch/skew → derivative fix above. Smooth normals = average adjacent face normals. Computing tangents in-shader can beat attributes. [gm-shaders-mini-normal-maps][limits]

## Golden ratio / low discrepancy
- `PHI 1.618034`, `1/PHI .618034`, `TAU 6.283185`, golden angle `2.399963`. [phi]
- n-sample rectangle: `vec2(i/n, fract(i*PHI))*size`. Vogel disk: `cos(i*GA + vec2(0,HPI))*sqrt(i/n)*r` (sqrt radius, else centre clusters). [phi]
- Golden rotations per layer/octave: 2D `mat2(.22252093,-.97492791,.97492791,.22252093)`; 3D GOLD above. [chaos][dot-noise]

## Precision & limits
- Minimums: lowp ±2 / 1/256 (colours); mediump 16384 / 1/1024 (UVs, normals); highp (positions, procedural noise). [limits]
- Wrap time (~600 s), test ×1000. [mistakes]
- ~32 texture taps/pixel conservative cap; ½–¼ res for costly effects. [limits]
- GLSL ES 1.00 lacks: int `%`/bitwise/uint, `textureGrad/textureSize/texelFetch`, `tanh`, `round/trunc`, `inverse/transpose/determinant`, `isnan`. `round(.5)` is implementation-defined → `floor(x+.5)`. [limits]
- Fragment shader only runs inside rasterised geometry → pad quads for outward glows/blurs. `discard` skips blend and depth. [limits]
- Divergence: a cheap pixel beside an expensive one pays the expensive cost. [fragcoord]

## Debugging
- Black ⇒ NaN: guard `sqrt/log/pow` (`max(x,0.)`), `pow(0,≤0)`, clamp `asin/acos`, epsilon divides. Mistyped uniforms silently read 0. [mistakes]
- Named constants/uniforms, distinct variable names. Visualise intermediates (normalise to 0..1, min/max, histogram, NaN/Inf/out-of-range checks, cost heatmap). Tools: RenderDoc, SHADERed. [mistakes][fragcoord]

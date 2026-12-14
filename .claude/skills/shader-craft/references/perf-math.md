# Performance, portability & math

## GPU performance
- Prefer `if`/ternary over `mix(A,B,step(x,y))` habits: compilers handle branches; branchless often adds ops. The real cost is **divergence** between neighbouring pixels. (Older blend-mode article uses mix+step — superseded.) [optimization]
- Bake expensive functions (noise, grading) into a LUT/texture; measure (size, count, taps matter). [optimization]
- Split across passes: separable 9×9 = 18 taps vs 81; 5×5 twice ≈ 9×9 (50 vs 81); 17×17 (289) = 4 passes of 25; Dual-Kawase faster still. Bloom: threshold pass then blur. Outlines/flood fill/JFA: multipass. [optimization][recursive-shaders]
- Cheapest stage wins: constant → CPU/uniform → vertex (interpolated for free; per-vertex lighting) → fragment. [optimization][vertex]
- Don't hand-fold constant expressions (`(sqrt(5.)+1.)/2.`): the compiler does. [optimization]
- Low loop counts, early `break`. Lowest precision that works on low-end (lowp colour, mediump UV, highp position). Minimal vertex attributes. [optimization][vertex]
- Two ping-pong targets handle any number of passes; don't allocate one per pass. [recursive-shaders]
- Golfing reveals shared subexpressions and mergeable passes. [code-golfing]

## Identities & compact idioms [code-golfing][shadertoy]
- `floor(x)=x-fract(x)`, `ceil(x)=x+fract(-x)`, `mod(x,y)=x-floor(x/y)*y`, `round(x)→floor(x+.5)`, `smoothstep(0.,1.,x)=x*x*(3.-x-x)` (x in [0,1]).
- `dot(v,v)` = squared length (no sqrt), `reflect(i,n)=i-dot(i,n+n)*n`.
- One call sin+cos: `cos(x+vec2(0,11))` ≈ (cos,sin) (11≈3.5π, err ~.004); rotation `mat2(cos(x+vec4(0,11,33,0)))`.
- `1.`, `1e3`, `vec4(1)` broadcast, `/.1` for `*10.`; group same-type declarations; share vec4 types; avoid int/float casts.
- Aspect-correct ray: `vec3 d = vec3(FC.xy*2.-r, r.x)/r.x` (z=1) (or `normalize(vec3((fc*2.-r)/r.y,-1.))`). [gm-shaders-mini-twigl][decoding-phosphor]
- DDA voxel step: `p += min(a=fract(-p*sign(d))*abs(d)+1e-4, min(a.y,a.z)).x/d;` [gm-shaders-mini-twigl]

## Porting
**GLSL → HLSL** [gm-shaders-mini-hlsl-1486931]: `vecN→floatN`, `matN→floatNxN`, `mod→fmod` (**truncates** — differs for negatives), `mix→lerp`, `fract→frac`, `inversesqrt→rsqrt`, `dFdx→ddx`; extras `saturate`, `rcp`, `clip`. `atan(y,x)→atan2(y,x)` (same order; article's swap is a bug). Textures and samplers are separate objects: `tex.Sample(samp, uv)`.

**WGSL / WebGPU** [webgpu]: `var` mutable, `let` immutable; `f32/i32/u32/bool`, `vec3f`, no bool vectors; only 32-bit types natively. `fn f(a: f32) -> vec2f {}`; `@vertex/@fragment/@compute`, `@builtin(position)`, `@location(n)`, `@group(g) @binding(b) var<uniform>`. Strict validation → consistent across drivers. Compute for particles, fluids, image filters, scatter writes. `texelFetch` enables Bikker's fast trilinear.

**ShaderToy / twigl →** [gm-shaders-mini-shadertoy-1392217][gm-shaders-mini-twigl]
- `iResolution` is vec3 (z=1); `iMouse.zw` = press pos, negated on release; paste Common into every pass.
- Buffers there are float → remap to [0,1] for 8-bit targets.
- **Always set alpha** (ShaderToy/twigl ignore it; engines blend with it).
- Y origin differs between platforms → flip `y = res.y - y`.
- Hunt undefined values (÷0, uninitialised vars, sqrt/pow/log of negatives) — show as black/white spots on some GPUs only.
- Keep licence headers; credit; ask for commercial reuse.

**GLSL ES quirks**: dynamic uniform-array indexing may fail on WebGL — loop with constant bound and `if(i==id){...;break;}`; no const arrays in ES 1.00 (use uniform arrays). [guest-bart]

## Spaces & matrices [vector-spaces][matrix]
- Texture space (fixed range), screen (`gl_FragCoord`, pixels), object, world (`World*vec4(p,1)`), view (centre origin, depth = view z — use for fog/SSAO), clip [-1,1] then ÷w.
- **w=1 points, w=0 directions/normals.**
- Column-major: `mat2(1,2,3,4)` column 0 = (1,2); `m[0]` is a column. `vec*mat` = per-column dot = transposed `mat*vec`. Last transform written first: `proj*view*world*p`.
- matN can't translate vecN → mat4, w=1. Shear `mat2(1,1,0,1)`. Square→triangular grid `mat2(1.155,0,.577,1)`.
- Camera position from view matrix: `-view[3].xyz*mat3(view)` (= −Rᵀt) [shadowmaps]. The matrix article's `-mat3(view)*view[3].xyz` is −Rt — wrong once the view rotates. ES 1.00 lacks inverse/transpose/determinant (glslify ports). Determinant sign = flipped space.
- Rotate about the object's own origin, then translate; don't rotate pre-baked world positions (rotates around world origin). [guest-bart]

## Vertex shader
- Varyings interpolate linearly (floats/vectors/matrices only). Per-vertex lighting is cheap with a retro look. [vertex]
- Displace before projecting (wind, water, shockwaves): `p.xy += cos(p.yx/8.+t)*12.;`. [vertex]
- Expand quads outward when a fragment effect must exceed the geometry (glow, blur). [vertex][limits]
- Flat normals via derivatives of a position varying (no edge aliasing). [vertex]
- Match shader attributes to what the draw supplies (missing UVs fail silently). [vertex]
- Build TBN in the vertex stage: `mat3(T, cross(N,T), N)`; fragment `n = normalize(TBN*(tex*2.-1.))`. [gaming-engineer]

## Rotation
- 2D: `mat2(cos(a),-sin(a),sin(a),cos(a))`; `vec*mat` rotates the opposite way to `mat*vec`. N-D = 2D rotations on axis pairs (`p.xy*=r1; p.xz*=r2;`). [gm-shaders-mini-rotation-1364623]
- Euler fine for yaw/pitch cameras; avoid for arbitrary axes/blending (gimbal lock). Undo = reverse order + swap mul side. [3d-rotation]
- **Axis-angle without quaternions** (unit axis): `v = mix(dot(v,a)*a, v, cos(t)) + sin(t)*cross(v,a);`. At fixed 270°: `a*dot(a,p) - cross(a,p)` — animate the axis instead. Quaternions only for interpolating orientations. [3d-rotation][decoding-phosphor]
- Full matrix (r=1-c): columns `(a.x*a.x*r+c, a.y*a.x*r+a.z*s, a.z*a.x*r-a.y*s)`, `(a.x*a.y*r-a.z*s, a.y*a.y*r+c, a.z*a.y*r+a.x*s)`, `(a.x*a.z*r+a.y*s, a.y*a.z*r-a.x*s, a.z*a.z*r+c)`. [matrix]

## Dot product [gm-shaders-mini-the-dot-product-1329407][imagination]
- Ruler along any axis: stripes `mod(floor(dot(p,dir)),2.)` (|dir| = frequency); luma; bit packing `dot(vec2(1,2),bits)`.
- Inverse-square falloff w/o sqrt: `1./dot(d,d)`. Lambert `max(dot(N,L),0.)` with L **toward** the light.
- Inside-box: `clamp(p,-h,h)==p` (think in fields, not branches).

## Feedback / ping-pong [gm-shaders-mini-recursive-shaders-1308459]
- Swap two targets each pass/frame; previous frame as input = ShaderToy buffers / twigl `b`. Keep values inside the target format's range (pack/remap on 8-bit).

## Shading odds & ends
- Weighted average `Σwx/Σw` unifies blur, octaves, CA. [math1]
- Fake ground-plane perspective: `pos = fc - res*.5; uv = pos/(res.y - pos.y*ratio) + .5;`. [math1]
- Log-polar for even twist: `log(length(p)) - t*.5`; seamless atan for filtered textures: `p.x>0. ? atan(p.y,p.x)/PI : 1.-atan(p.y,-p.x)/PI`. [creative-code]
- Multi-light loop: `vec4(pos, range)`, falloff `max(1.-distance(P,Lp)/range,0.)`, `L = normalize(Lp-P)` (article has it reversed), spec `pow(max(dot(reflect(-L,N),V),0.),shininess)`. Half-Lambert bounce ambient: `.35+(dot(L,N)*.5+.5)*.65`. [gaming-engineer]
- Volumetric glow accumulation: `(cos(d/.1+vec4(0,2,4,0))+1.)/d*z` per step; scale steps ×0.04–0.05 for distorted fields; tanh at the end. [decoding-phosphor]

## Reading math [readingmath]
- `‖v‖`=length, â=normalize, `⋅`=dot, `×`=cross, Σ=summing loop, Π=multiplying loop; subscripts start at 1. `[a,b]` closed, `fract`∈[0,1), `sign`∈{-1,0,1}. Complex results (sqrt/log of negatives) are undefined in GLSL — handle explicitly.

## Workflow [creative-code][code-golfing]
- Crude prototype → fix artifacts (seams, uneven distortion) → tune constants. Learn borrowed code by tweaking it.

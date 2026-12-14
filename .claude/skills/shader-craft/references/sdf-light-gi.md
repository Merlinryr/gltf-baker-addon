# SDF, raymarching, lighting, shadows, volumetrics & GI

## SDF basics [sdf][gm-shaders-mini-sdf-tricks]
- Negative inside, positive outside. Start from iq's exact primitives (iquilezles.org distfunctions).
- Circle/sphere `length(p)-r`; box `b=abs(p)-s; length(max(b,0.))+min(max(b.x,b.y),0.)`. Any consistent unit (px, texel, world). Invert for rooms/tunnels: `R - length(p)`.
- Round `d - k` (shrink base first); outline `d - t`; shell `abs(d)-t`; onion `abs(mod(d+sp/2.,sp)-sp/2.)-t`.
- Union `min`, intersect `max`, subtract `max(a,-b)`. Union breaks interior distance; intersect/subtract break exterior → wrong outlines, extra march steps. No general fix (case-by-case or regenerate via JFA).
- Smooth union (non-exact): `-k*log2(exp2(-a/k)+exp2(-b/k))`.
- Displace distance / twist coordinates only when exactness isn't needed; more distortion = less reliable marching.
- Mirror `p.y=abs(p.y)`; across dir `p - 2.*dir*max(dot(p,dir),0.)`; avoid mirror planes not perpendicular to edges (concave corners break the field).
- Repeat `mod(p+sp/2.,sp)-sp/2.` — thousands of instances for the cost of one. Asymmetric shapes seam → evaluate ±1 neighbour cells and min.

## 2D SDF rendering
- AA: `clamp(.5 - d/spread, 0., 1.)`, spread 1–3 px (2 preferred). Pixels are coverage, not on/off. [gm-shaders-mini-sdf-tricks]
- Glow / soft drop shadow / area lights: feed distance into a falloff (below). [sdf][gm-shaders-mini-lights]

## Raymarching [gm-shaders-mini-raymarching-1351092]
```glsl
for(int i=0;i<100;i++){ float s = map(ro+rd*d); d += s; if(s<EPS || d>MAX) break; } // EPS .01, MAX 50
```
- Never step more than the sampled distance (clipping artifacts). 50–100 steps; early out on hit/miss.
- Ray: `normalize(vec3(px - .5*res, res.y))` then rotate by the view.
- Same SDF on CPU works for collisions (6-tap central-difference normal, push out). [gm-shaders-mini-mandelbots]
- Low-res depth pre-pass gave little speedup + artifacts. [gm-shaders-mini-mandelbots]

## Soft shadows & AO [gm-shaders-mini-mandelbots]
```glsl
for(float s=start*(1.+.4*dither); s<end; s*=1.4){ light *= clamp(map(p+L*s)/s*2., .002, 1.); it++; }
return pow(light, 2./it);
```
- Geometric step growth, dithered start. AO: same along the normal, 2 samples suffice.
- Many lights → deferred G-buffer (8-bit colour/normal, 32f position, 16f lighting); batching 8 lights per pass beat 1 per pass. Line lights: nearest point on segment (+ point lights at ends). Forward-render a capped number of raymarched objects instead of separate full-screen layers.

## Volumetrics [volumetric]
- Use a density field that forces small steps + a passthrough minimum: `abs(sdf)/1.6 + .1`. Distort cheaply with a gyroid: `3.5 - .25*length(p.xy) + .5*dot(sin(p), cos(p*.618).yzx)`.
- Accumulate colour every step instead of shading once: `v=vol(p); p+=rd*v; col += vec3(3,2,1)/v;` (safe only because v>0). Tonemap with tanh.
- Clouds/smoke front-to-back: `c = mix(c, vec4(rgb,1), (1.-c.a)*a)`; break at `c.a > .998`.

## Screen-space volumetric fog & shafts [volume-shadows]
- Inputs: depth buffer, (cascaded) shadow maps, Perlin + blue noise, 4 far-plane corners from CPU.
- View ray: interpolate far corners in the vertex stage (`n = int(uv.x)+int(uv.y)*2`), **re-normalize in fragment**. End = `cam + ray*mix(near,far,depth)`.
- March cam→fragment, 24 samples at ¼ res. 3D-ish density from three planar noise taps at incommensurate scales (.00051, .00063, .00047).
- Shadow each sample via shadow matrix; `total *= 1. - shadowed*step`.
- **Jitter start with blue noise** (`mod(fc,128.)/128.`) — even spacing misses thin shafts; doubling samples barely helps.
- Post: ¼ res → tint → filtered upscale → 2-pass blur → add. Halve strength to hide crawl; animated noise/TAA.
- Cascades: ~3 sub-frusta; material selects by coordinate check.

## Shadow maps [shadowmaps]
- Depth pass: write `gl_Position.z` to an `r32float` target, blending **off**; re-render only when light/casters move.
- Lookup: `uv = p.xy/p.w*vec2(.5,-.5)+.5` (y flip engine-dependent); hard test `depth + BIAS > p.z`.
- Always bias (start .001; acne → raise; peter-panning → lower). Slope-scaled: `slope = 1./max(-n.z,.1)` in shadow space, add `BIAS*slope`.
- Soft single-tap ramp: `clamp((texture(map,uv).r - p.z)/p.w*2e3 + 2., 0., 1.)`.
- Edge fade + behind-light cull: `e=max(1.-suv*suv,0.); sh = e.x*e.y*float(proj.z>0.)` (invert for outdoor).
- **Filter comparison results, never depths.** Bicubic 4-tap with smoothstep weights; best: Fibonacci disk, blue-noise start angle, golden rotation `mat2(-.7373688,-.6754904,.6754904,-.7373688)` per tap, radius `r*sqrt(i)`.
- Small radii (cache), few taps, depth-aware blur after.
- Shade in shadow space: light is −Z, so `N·L = -n.z`.

## Lights [gm-shaders-mini-lights]
- Clear light buffer to ambient, add lights, multiply onto scene. Not subtract.
- Falloffs: inverse `.05/d` (never reaches 0 — avoid with radius quads), linear `max(1.-d*3.,0.)` (ugly), squared `pow(max(1.-d*2.,0.),2.)` (recommended 2D). Physical 1/d² ≈ 1/d after gamma.
- ≤32 lights: forward loop over a uniform array; more: deferred with light-radius quads. No 8-bit accumulation.

## Shading [gm-shaders-mini-shading][shadowmaps][gaming-engineer]
- Lambert `max(dot(N,L),0.)`. 2D bump from heightmap: `normal = atan(texel.y, (h0-h1)*depth); max(cos(normal-lightPitch),0.)`.
- Wrapped soft diffuse: `l = .5-.5*n.z; l *= l*(shadow*.95+.05)`.
- Phong `pow(max(reflect(eye,n).z,0.),EXP)*AMT`, screen-blend: `1.-(1.-col*l)*(1.-spec)`.
- Linearize textures before lighting, re-encode after. Alpha cutout at .5.

## Environment maps [gm-shaders-mini-environments-1475397]
```glsl
vec2 uv = vec2(atan(d.y,d.x)/PI*.5+.5, asin(clamp(d.z,-1.,1.))/PI+.5);   // clamp avoids NaN
```
- Sky `dir = normalize(worldPos - cam)`; reflection `reflect(dir, N)` with `N = normalize((World*vec4(n,0)).xyz)`. Same lookup for refraction / env lighting. PolyHaven HDRIs are CC0.

## 2D fluids / metaballs [gm-shaders-mini-fluids-1507038]
- Soft particles into a separate target (separate alpha blending), then `a = smoothstep(.7,.8,pow(water.a,2.))`; tint `mix(c, c*water.rgb, a)`. Refraction: 4-tap alpha gradient offsets UVs, slight zoom inward.

## Jump flooding [gm-shaders-mini-jfa][yaazarai-gi]
- log₂ passes with halving jumps (…, 4, 2, 1); each: 3×3 taps at ±jump, keep closest seed offset (RG). 8-bit: `(off+127.)/255.` (±127 px) — float or 2-byte packing for more. Skip out-of-bounds taps.
- Seed from opaque texels on the first pass only. Distance `length(off)`, direction `normalize(off)` → outlines, glow, soft shadows, gravity. Non-square targets: compute in pixels, scale by `length(res)`. [radiance-cascades2]

## 2D GI (ray casting) [yaazarai-gi]
- Per pixel: N evenly spaced rays, march the JFA SDF 32–64 steps, sum hit colours (emissive = light, black = wall). Early-out inside walls.
- Constant brightness normalisation; implicit bounces by feeding back the previous frame.
- Rotate rays by per-pixel blue noise ×TAU, animated (`fract(blue + PHI*t)`; 2D: `mod(blue*TAU + t/TAU, TAU)`) + temporal filter.

## Radiance cascades [radiance-cascades][radiance-cascades2]
- Penumbra hypothesis: near = high spatial res, far = high angular res. Each cascade: ¼ probes, 4× rays, interval 4× longer starting 4× further. Equal memory per cascade.
- Interval i: `start = I0*(1.-pow(4.,i))/(1.-4.)`, `len = I0*pow(4.,i)`. Count: until start > screen diagonal. Leak fix: extend range by next cascade's probe spacing.
- Ray angle `(idx+.5)/count*TAU`. March only within the interval; alpha = visibility (1 = no hit). Lights emit only at surface: ray starting inside a light above cascade 0 → 0.
- Merge top-down, only non-hit rays, bilinear over 4 N+1 probes (4 rays each). Pre-average 4 rays per texel (16→4 taps, −75% memory). Direction-first layout lets hardware bilinear merge in one tap (clamp 1 probe in from block borders); mostly a debugging win, not inherently faster.
- Raymarch + merge in one pass per cascade (<100 lines). Final: average cascade-0 rays per probe, filtered upscale. Sky integral merged into the top cascade.

## Voxels [voxels2]
- Without 3D textures, store z-slices as 2D tiles (`RES = cell w, cell h, cells across, cells down`; 16k texture ≈ 1024×1024×256):
  ```glsl
  vec2 block_to_uv(vec3 b){ b.z = clamp(b.z, 0., RES.z*RES.w-1.);
    return fract(b.xy/RES.xy)/RES.zw + fract(floor(b.z/vec2(1,RES.z))/RES.zw); }
  ```
  Pre-generate and edit the map in the texture rather than evaluating the world each frame. DDA traversal: see golfed step in perf-math.md (full article paywalled).

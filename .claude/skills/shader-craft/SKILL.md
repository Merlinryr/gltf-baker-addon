---
name: shader-craft
description: Shading best practices distilled from all 80 GM Shaders Mini articles (XorDev). Use when writing, reviewing or debugging any shader, TSL node graph or post effect in this repo — tonemapping/HDR, gamma & color, noise (hashing, cheap alternatives, fractal), anti-aliasing, derivatives, mipmaps/LOD, blur/bloom/dither, SDF & raymarching, lighting, shadows, volumetrics, GI, performance and portability.
---

# Shader craft

Core rules first; details, formulas and snippets live in `references/`. Load only the file you need:

| Topic | File |
|---|---|
| Gamma, tonemapping, OKLab, blend modes, bloom, blur, dither, CA, CRT, formats/MRT, art direction | [references/color-post.md](references/color-post.md) |
| Hashing, value/Perlin/Worley/Simplex, dot noise, turbulence, chaos, fractal noise, AA, FXAA, derivatives, mipmaps, texels, filtering, scaling, normal maps, golden ratio, precision, debugging | [references/noise-aa-textures.md](references/noise-aa-textures.md) |
| GPU performance, golfed identities, GLSL/HLSL/WGSL porting, spaces & matrices, vertex work, rotation, dot product, ping-pong | [references/perf-math.md](references/perf-math.md) |
| SDF ops, raymarching, soft shadows/AO, volumetrics, shadow maps, lights, shading, env maps, JFA, radiance cascades, voxels | [references/sdf-light-gi.md](references/sdf-light-gi.md) |

Snippets are GLSL as in the source; translate to TSL (see "This repo" below). Rules tagged `[slug]` → `https://mini.gmshaders.com/p/<slug>`.

## Golden rules

### Color & tonemapping
1. **Light, blend, blur in linear space.** Decode sRGB inputs, do math, encode once at output. Gamma-2 shortcut for loops: accumulate `c*c*w`, output `sqrt(sum/wsum)`. [gamma]
2. **Never let HDR clip — tonemap.** Per-channel clipping shifts hue (orange→yellow, green→cyan). Accumulate lights additively in a float target, tonemap **once** at the end. [tonemaps]
3. **Pick the curve for the look:** ACES (Narkowicz) = punchy/darker; Hable = soft roll-off (pre-scale ×16); Unreal3 `x/(x+.155)*1.019` = bright, **has gamma baked in → no extra sRGB encode**; `tanh(x)` = quick drop-in, darker/saturated, scale input first for huge glows. [tonemaps][func-tanh]
4. **Intermediates that exceed 1 or accumulate across passes → `rgba16float`.** 8-bit compounds 1/255 rounding each pass (banding, washed bloom). 32-bit only for sims/precise depth. [mini-formats]
5. **Perceptual mixes in OKLab** (gradients, palette picks); RGB mixes of complementary hues go through grey. [oklab]
6. **Dither before quantizing to 8-bit** (gradients, fog, additive LDR lights). Blue noise texture > Bayer > white noise. [gm-shaders-mini-dither][mistakes]

### Noise
7. **Cheapest noise that looks right wins.** Order of preference when sampled many times/pixel: dot noise (gyroid, no hash) → turbulence (sine warps) → baked noise texture → value → Perlin → Simplex (3D/4D) → Worley (3^N taps). [dot-noise][turbulence][noise3]
8. **Avoid Worley in 3D+**: use layered rotated grids ("efficient chaos") — O(layers) instead of 27/81 taps. [chaos]
9. **Bake expensive or fractal noise into a tiling texture/LUT** when it doesn't need to animate; keep procedural when it needs range, animation or dimensions. [noise3][optimization]
10. **Octaves: weighted average + rotate between octaves** (`p *= mat2(1.6,1.2,-1.2,1.6)`, weight ×0.5, ~6 octaves, divide by weight sum). Rotations (golden angle) kill axis alignment. Tileable noise: no rotation, swap+offset axes. [noise2][noise3]
11. **Sine hashes need `highp` and irregular constants**; break on mobile/low precision. Prefer integer hashes where available (WGSL/GLSL 3+). [limits]
12. **Animate noise for temporal accumulation**: `fract(blue + PHI*frame)`. [yaazarai-gi]

### Aliasing
13. **No hard edges.** `step`/`dist<r` → analytic coverage: `clamp(0.5 + d/fwidth(d), 0, 1)`; better: `length(vec2(dFdx(d),dFdy(d)))` (L2), guard zero. Use pixel-unit distances for SDFs (1 px ramp; 2 px for softer). [antialiasing]
14. **Differentiate the continuous source, not `fract`/`floor` output.** Discontinuous inputs break both AA and mip selection (2×2 quad seams). [antialiasing][mipmaps]
15. **Fix the source before post-AA.** FXAA is a cheap last resort (softens, misses corners/equal-luma edges); supersampling is brute force. [antialiasing][gm-shaders-mini-fxaa]

### Mipmaps & textures
16. **Enable mipmaps on minified textures** (+33% VRAM, fixes moiré/flicker, usually faster). Linear-mip default; anisotropic for grazing surfaces. [mipmaps]
17. **`fract(uv)` + mipmaps = seams** → use hardware repeat, or `textureGrad(tex, fract(uv), dFdx(uv), dFdy(uv))`. [mipmaps]
18. **Mip bias = free blur** (DoF, glow, soft reflections); LOD = `0.5*log2(max(dot(dx,dx),dot(dy,dy)))` with `dx = dFdx(uv)*texRes`. [mipmaps]
19. **Sample texel centers**: `(floor(uv*res)+0.5)/res`. Bilinear taps at ±0.5 texel give a free 4-for-9 blur. [gm-shaders-mini-interpolation-1430549][blur2]
20. **Straight-alpha + linear filtering = dark fringes** → premultiplied alpha. [gm-shaders-mini-interpolation-1430549]
21. **Distance-blended log-scale sampling ("fractal texturing")** removes both far tiling and near blur on natural surfaces. [gm-shaders-mini-fractal-texturing-1408552]

### Blur, bloom, post
22. **Every blur = weighted average ÷ weight sum.** Separable Gaussian (H+V), precomputed weights, bilinear taps between texels, downsampled. ≤ ~25 taps/pass; more passes > more taps. [blur-philosophy][blur2]
23. **Bloom only what should glow** (dedicated emitter buffer, or `smoothstep(0.6,0.8,luma)` threshold), then add several increasingly wide blurs instead of one Gaussian. [gm-shaders-mini-bloom]
24. **Disk/scatter sampling uses the golden angle** (Vogel: `r = sqrt(i/n)`, angle `i*2.39996`) and jitters the start per pixel with blue noise. [phi][shadowmaps]
25. **Combining passes:** sample counts multiply. Put the many-tap pass innermost only if its expensive work can be hoisted out. [combiningshaders]

### Performance
26. **Branches are fine if neighbouring pixels agree.** Prefer clear `if`/ternary over `mix(step())` tricks; divergence is the real cost. [optimization]
27. **Move work up: constant → uniform/CPU → vertex → fragment.** Don't hand-fold constants; the compiler does. [optimization]
28. **Split many-neighbour effects into passes** (separable blur, JFA, bloom); ping-pong between 2 targets; run costly effects at ½–¼ res and upscale. [optimization][recursive-shaders][limits]
29. **Wrap `time`** (~600 s cycle) and test with time ×1000 — float precision decays. [mistakes]
30. **Budget per-pixel cost variance**; break loops early (raymarch hit/miss, front-to-back alpha > 0.998). [fragcoord][volumetric]

### Robustness
31. **Black pixels ⇒ NaN.** Guard `sqrt/log/pow` (`max(x,0.)`), clamp `asin/acos` to [-1,1], no `pow(0, ≤0)`, epsilon every divide. [mistakes]
32. **w = 1 for points, w = 0 for directions/normals**; matrices are column-major; `v*M ≠ M*v`. [vector-spaces][matrix]
33. **Raymarch: step ≤ distance, 50–100 steps, EPS≈0.01**; distortions/smin make the field non-exact → shrink the step (heavily distorted glow fields used ×0.04–0.05). [gm-shaders-mini-raymarching-1351092][sdf][decoding-phosphor]
34. **Shadow maps: always bias** (start 0.001, slope-scaled), filter the *comparison results* never the depths, fade at the map edges. [shadowmaps]
35. **Undersampled effects (soft shadows, volumetrics, GI): blue-noise jitter + temporal blend**, not more samples. [volume-shadows][gm-shaders-mini-dither]
36. **Debug by visualising**: `tanh(v)` or `v/scale` into a channel; histogram for value range. [func-tanh][fragcoord]

### Art direction
37. **Use the full value range** (check histogram), 2–3 colour palettes, large-scale hue gradient for character, detail at multiple scales, motion slower than you think (test ±50%). [design-choices][visdev]

## This repo (Three.js WebGPU + TSL)

- **Tonemapping/output:** `src/render/pipeline.ts` builds a `RenderPipeline` whose `outputColorTransform` (default `true`) applies the renderer's `toneMapping` + output colour space once, after all effects. `src/main.ts` sets `ACESFilmicToneMapping` (alternatives: `AgXToneMapping`, `NeutralToneMapping`). For a custom curve, apply a TSL `Fn` as the last effect and set `toneMapping = NoToneMapping` so it isn't applied twice. Effects receive the scene `pass()` output (linear, pre-tonemap), so bloom thresholds are linear values.
- **Render targets / storage textures holding HDR or accumulated data:** `type = HalfFloatType` (see `prism-flow.ts`). Colour textures: `colorSpace = SRGBColorSpace`; data textures (normals, noise, LUTs): leave linear.
- **TSL equivalents:** `dFdx`, `dFdy`, `fwidth`, `mix`, `smoothstep`, `fract`, `select(cond, a, b)` for ternaries; texture node `.level(n)`, `.bias(n)`, `.grad(dx, dy)` for LOD control.
- **Heavy, static fields** (noise, height, gradients): bake once in compute into a storage texture, sample in fragment — the existing `prism-flow.ts` pattern is rule 9 in practice.
- **Post-AA:** `fxaa()` exists in effects; it is the fallback, not a substitute for analytic AA (rule 15).
- **Reuse:** before writing a new hash/noise/rotation/tonemap helper, grep `src/utils/` — add new shared TSL helpers there, not inline in scenes.

## Coverage notes
All 80 sitemap articles fetched and read, but only the free portion of paid posts: `10-math` and `voxels` (intro only, DDA missing), `volumetric` (ends after blending), `func-tanh` (alternatives + performance gated). Ending at a figure/link (content likely in images): `chaos`, `blur2`, `readingmath`. Index/announcement only: `tutorial-overview`, `new-gm-shaders-tutorial-792868`, `video-interview-with-outsider-supply`, `gm-shaders-extended-color-effects-1049378`, `modeling-the-world` (body on Codrops). Source code bugs are flagged inline in the references.

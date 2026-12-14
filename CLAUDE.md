```markdown
# [CLAUDE.md](http://CLAUDE.md)

## Save context

- Before reading a whole file, grep first and only read the parts you need.
- To understand the whole project, send a subagent to look and bring back only the summary.
- Show me the diff, not the whole file.
- Don't restate anything we've already decided in this session.
- Reuse existing logic across the app
- When we switch tasks, suggest /compact or a new session.
- Keep answers short by default.
- Slowness is a bug. Never mistake patience for progress. When a workflow drags, stop waiting it out; diagnose the bottleneck, fix it before you run it again, and record reusable findings in your project notes.

## Coding rules

- Do no create unnecessary new abstractions
- Do not create implicit state machines.
- Always use coherent sources of truth.
- Always separate concerns.
- Always go for flexibility, modularity and simplicity when it comes to syntax. Keep things short, but accurateà
- Simplicity first: minimum code, any overengineering shows at a glance

## Frontend rules (Vue/Nuxt)

- Lightweight: the least code that works. Little to no comments.
- No implicit state machines: model states explicitly (one status value), never through combinations of booleans.
- Atomic structure: `components/atoms`, `components/molecules`, `components/organisms`.
- A component past ~150–200 lines moves its logic into a composable (`composables/`).
- Reusable pure logic goes into small utils (`utils/`).
- Separate concerns: components render, composables hold state and behaviour, utils compute, server owns rules.
- A handful of sources of truth (stores, server state). Never spread one piece of logic across components.
- All config (Nuxt, Vite, UnoCSS, Wrangler, Drizzle, `.env`) lives in `/config` at the root.
- Vite (Nuxt default). UnoCSS for all styling; plain CSS only when UnoCSS cannot express it, SCSS never unless justified.
- Visual design follows `docs/design-rules/`. `tokens.json` is the token source of truth: the UnoCSS theme imports it, never copies values.

## Documents architecture

You are to stick to the document architecture below:

- `docs/milestones/` holds the project milestones in the format `M0X_MILESTONE_TITLE.md`.
- `docs/research/` holds the technical research and brainstorming.
- `docs/reviews/` holds the architecture reviews.
- `docs/design-rules/` holds the visual design system: `DESIGN.md` (style and components), `tokens.json` (tokens), `theme.md` (reference only).

```


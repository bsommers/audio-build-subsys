# Checkpoint — 2026-12-06

**State:** planning only; no code yet.
- Remote: `origin` → github.com/bsommers/audio-build-subsys (private), branch `main`; commit directly to main, no PRs yet.
- Plan: `specs/001-audio-build/plan.md` — multi-provider AI audio toolkit (`audio_build`):
  library + CLI + MCP server + live console.
- **Priority: Google first** (owner has Google AI Ultra 20x: $100/mo Gemini API credits + Flow Music allowance).
  v1 providers in order: lyria, lyria-live, flow-music (gated on Task 1 ToS/credential check),
  gemini-tts, lyria-vertex; procedural (offline SFX fallback) and fake (tests). Non-Google providers deferred.
  AI Studio Gemini also powers `assist.draft` (prompt/lyrics) and `assist.review` (audio critique, best-of-N).
- Credit tracking: usage ledger + `audio-build usage` against Ultra allowances.
- `.gitignore` excludes `specs/*.mhtml` (raw capture contains personal data).

**Next:** Task 1 (Google provider spikes; needs the owner's AI Studio key and their decision on the
Flow Music bridge), then Task 2 (scaffold + contracts).

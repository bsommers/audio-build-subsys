# Licensing

Each generated file has a `.audio.json` provenance sidecar. The `license_ref` field
names the terms that govern the output:

| `license_ref` value | Provider | Terms |
|---|---|---|
| `https://ai.google.dev/gemini-api/terms` | `lyria`, `gemini-tts` | Gemini API Terms of Service |
| `procedural` | `procedural` | Public domain (see [below](#procedural)) |
| `fake` | `fake` | Test use only (see [below](#fake)) |

---

## `lyria` — Google Lyria {#lyria}

**Governing terms:** [Gemini API Terms of Service](https://ai.google.dev/gemini-api/terms)

### Commercial use

The Gemini API Terms permit use of output in products and services, subject to the
general Google API Terms and the Gemini API prohibited-use policy. Review the current
terms before shipping generated music commercially; they may change.

Key points (read the actual terms — this summary is informational only):
- Output may be used in applications built on the Gemini API.
- Lyria output is SynthID-watermarked (see [SynthID](#synthid) below); the watermark
  cannot be removed and travels with the audio.
- Reverse-engineering the model or using output to train a competing model is prohibited.
- Output may not be used to infringe copyright or for prohibited purposes listed in the
  [Gemini API Prohibited Use Policy](https://ai.google.dev/gemini-api/terms#prohibited-use).

### Content filters {#lyria-filters}

Lyria filters requests at the API level. Two filter codes are mapped to `ContentFiltered`:

| API code | Trigger | Suggested action |
|---|---|---|
| `recitation` | Output matches copyrighted material | Reword the prompt; remove artist/song names |
| `prohibited_content` | Prompt matches prohibited-use categories | Reword the prompt |

False positives occur with ordinary prompts. Rewording (synonym substitution, changing
genre descriptors) usually resolves them.

---

## `gemini-tts` — Gemini Text-to-Speech {#gemini-tts}

**Governing terms:** [Gemini API Terms of Service](https://ai.google.dev/gemini-api/terms)

The same terms apply as for Lyria (see [above](#lyria)). Speech output is also
SynthID-watermarked.

### Content filters

The TTS models apply content moderation to input text. Requests that violate the
prohibited-use policy raise `ContentFiltered`. The TTS models do not expose a
`recitation` code.

---

## `procedural` — Offline SFX synth {#procedural}

The procedural synth generates audio entirely in Python from parameterised waveforms.
It uses no third-party data, samples, or trained models. The output is in the public
domain — there are no restrictions on commercial use.

---

## `fake` — Test double {#fake}

The fake provider generates a deterministic sine tone. It is intended only for tests
and dry-runs; do not ship fake-provider output in a product.

---

## SynthID watermark {#synthid}

Google embeds a [SynthID](https://deepmind.google/technologies/synthid/) watermark in
all Lyria and Gemini TTS output. SynthID is an imperceptible digital watermark that
survives common audio transformations (compression, re-encoding, light editing).

The `provenance.watermark` field in the `.audio.json` sidecar records whether SynthID
was applied. For Google providers this is always `"SynthID"`; for `procedural` and
`fake` it is `null`.

**The watermark cannot be removed by audio-build**, and removing it via other means
may violate the Gemini API Terms.

---

## Practical guidance for game developers

1. **Prototype freely.** Offline `procedural` SFX and `fake` outputs carry no
   restrictions.
2. **Check terms before shipping.** The Gemini API Terms govern all Lyria and Gemini TTS
   output. Review the current version of the terms at
   `https://ai.google.dev/gemini-api/terms` before each commercial release.
3. **Keep sidecars.** The `.audio.json` provenance record is your paper trail for every
   generated asset. Do not delete it.
4. **Avoid named artists and songs.** Naming copyrighted works in Lyria prompts triggers
   the `recitation` filter and may also raise licensing concerns independent of the API.

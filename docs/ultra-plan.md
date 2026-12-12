# Google AI Ultra — Monthly API Credits

The Google AI Ultra 20x plan includes $100 / month in Gemini API credits. These credits
cover all Lyria and Gemini TTS calls made with your AI Studio key.

## 1. Claim your credits in AI Studio

1. Go to [AI Studio](https://aistudio.google.com) and sign in with the Google account
   that has the Ultra subscription.
2. Navigate to **Plan & billing** (or **Subscription**) in the left sidebar.
3. The page shows your current plan. Ultra subscribers see a **monthly API credit
   balance** (typically $100). Credits reset on the first of each month.
4. If the credits are not showing: confirm the subscription is active under your Google
   One account; there is sometimes a propagation delay of a few hours after subscribing.

## 2. Create an API key

1. In AI Studio, click **Get API key** → **Create API key in new project** (or choose
   an existing project).
2. Copy the key — it starts with `AIza`.
3. Store it in `~/.config/audio-build/credentials.toml`:

```bash
mkdir -p ~/.config/audio-build
cat > ~/.config/audio-build/credentials.toml <<'EOF'
GEMINI_API_KEY = "AIza..."
EOF
chmod 600 ~/.config/audio-build/credentials.toml
```

The key is associated with your Ultra-subscribed account; API calls draw from the
monthly credit balance until it is exhausted, then switch to pay-as-you-go billing.

## 3. Set the allowance in audio-build

audio-build tracks spend locally and warns when you approach the monthly limit.
The default allowance is $100, matching the Ultra plan:

```toml
# ~/.config/audio-build/config.toml  (create if it does not exist)
[allowances]
api_credits_usd = 100.0
```

Adjust this if your plan has a different credit amount.

## 4. Check spend with `audio-build usage`

```bash
# Current month
audio-build usage

# A specific month
audio-build usage --month 2026-12
```

Output example:

```
2026-12: $1.32 of $100.00, 18 paid call(s)
```

Warnings appear at 80 % of the allowance; builds refuse past 100 % unless
`--allow-overage` is passed.

**Note:** audio-build's spend ledger (`~/.local/share/audio-build/usage.jsonl`) uses
list prices read from provider documentation. It is an estimate, not a billing record.
For the authoritative figure, check **AI Studio → Plan & billing → Usage**.

## 5. Understand the cost model

| Provider | Model | Approx. cost |
|---|---|---|
| `lyria` | `lyria-3.5` (full song) | $0.08 / request |
| `lyria` | `lyria-3-clip-preview` (stinger) | $0.04 / request |
| `gemini-tts` | `gemini-3.8-flash-tts` | ~$0.0001–0.001 / line |
| `gemini-tts` | `gemini-3.8-flash-lite-tts` | ~$0.00005–0.0005 / line |
| `procedural` | — | free |
| `fake` | — | free |

A manifest-driven build shows the cost estimate before spending anything:

```bash
audio-build plan examples/audio.toml
# 3 to build, 1 up to date, 0 blocked; about $0.24
```

## 6. Lyria-Vertex and credits

The `lyria-vertex` provider (not yet implemented; Task 14) uses Vertex AI, which bills
to a GCP project. Whether Vertex usage draws from Ultra credits depends on whether your
GCP billing account is linked to the same Ultra subscription. Verify in the Google Cloud
console before using it.

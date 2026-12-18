# KeyCraft Studio — Tactile Touch Typing Tutor & Eval Lab

Zero-dependency, offline-ready Touch Typing Tutor webapp forked from [`Theneonblvck/touch-typing-tutor-eval`](https://github.com/Theneonblvck/touch-typing-tutor-eval) (`calibration/gold_reference/index.html`, verified **100.0/100 Tier 1B Playwright Behavioral Oracle**, **0 `axe-core` critical/serious violations**, and **7/7 live DOM self-tests**).

## Live Deployment

- **Primary URL (GCP Firebase Hosting Spark Free Tier)**: https://keycraft-studio.web.app (mirror: https://keycraft-studio.firebaseapp.com)
- **Companion Eval & DOE Lab**: https://keycraft-studio.web.app/lab

## What's Included

- **`/` (`public/index.html`) — KeyCraft Studio Production Webapp**
  - 7 progressive lessons (`Home Row`, `Top Row`, `Bottom Row`, `Shift & Punctuation`, `Words & Flow`, `Code & Symbols`, `Numbers & Data`)
  - Adaptive weak-key drill generator weighted by per-key error rate and latency
  - Interactive 10-finger QWERTY keyboard with opposite-hand Shift dual illumination and tactile F/J homing bars
  - Custom Text modal (`15–500` printable ASCII chars, safe `.textContent` rendering)
  - `Sunlit Stone` / `Mechanical Slate` dark theme toggle (persisted in `localStorage`)
  - Per-key accuracy/latency heatmap, session history, JSON telemetry export, and stats reset
  - Click-free Web Audio feedback, WCAG AA contrast, non-color wavy underline error cues, CapsLock warning, and `Self-Test` button (`window.__runTypingSelfTests()`)
  - Installable PWA manifest + offline-capable network-first Service Worker (`sw.js`)
- **`/lab` (`public/lab.html`) — Eval & DOE Lab**
  - Zero-CDN interactive dashboard covering 3-Anchor Calibration, Resolution-IV `2^(7-3)` Fractional Factorial DOE vs. OFAT, Cross-Model Presets & 3D Pareto Frontier, and the `MODE: EVOLVE` Promotion Gate Simulator.

## Local Development

```bash
npm start
# Serves http://0.0.0.0:8080 (with /healthz, clean URLs, gzip, and security headers)
```

## Deployment Options

### 1. GCP Firebase Hosting (Spark Free Tier — $0, no billing account required)
```bash
python3 scripts/deploy_firebase_hosting.py
```

### 2. Railway (Turnkey Docker)
Includes `railway.json`, `Dockerfile`, and zero-dependency `server.js` with `/healthz`:
```bash
railway up
```
Or connect `https://github.com/Theneonblvck/keycraft-studio` directly in the Railway dashboard.

### 3. GCP Cloud Run (Always Free Tier — requires an open GCP billing account)
```bash
gcloud run deploy keycraft-studio \
  --source . \
  --region=us-central1 \
  --allow-unauthenticated \
  --min-instances=0 \
  --memory=256Mi
```

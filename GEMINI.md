---
description: Project rule configuring Google Cloud (Cloud Run & Firebase Hosting) as default deployment targets for KeyCraft Studio.
---

# KeyCraft Studio — GCP-First Deployment Policy

- **Primary hosting & compute**: Default to **Google Cloud (GCP)**:
  - **Firebase Hosting (Spark Free Tier)**: `python3 scripts/deploy_firebase_hosting.py` (`firebase.json` + `.firebaserc`).
  - **Cloud Run**: `gcloud alpha run deploy keycraft-studio --source . --no-build --base-image=nodejs22 --run-upload --region=us-east1 --allow-unauthenticated --labels=managed-by=antigravity --quiet` (add `--max=1 --no-cpu-boost` on Starter Tier).
- **Account-agnostic project discovery**: Never hardcode a single account's private project as the sole target. `scripts/deploy_firebase_hosting.py` resolves `FIREBASE_PROJECT_ID` → `gcloud config get project` → `.firebaserc` → accessible `ACTIVE` projects, and refuses to overwrite any project's default `site_id == project_id` site.
- **Secondary compatibility**: `Dockerfile` and `railway.json` are kept purely for optional container portability; do not switch primary workflows away from GCP unless explicitly requested.
- **Security**: Never print or log access tokens, keep zero external CDN dependencies in `public/`, and preserve all Tier 1B Playwright & `axe-core` WCAG AA invariants.

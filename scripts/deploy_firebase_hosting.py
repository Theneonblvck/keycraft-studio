#!/usr/bin/env python3
"""Zero-dependency Firebase Hosting (GCP Spark Free Tier) deployer using REST API v1beta1.

Account-agnostic project discovery priority:
  1. FIREBASE_PROJECT_ID env var
  2. Active `gcloud config get project --quiet`
  3. `.firebaserc` (`projects.default`, then `projects.production`)
  4. Accessible ACTIVE projects from `gcloud projects list --limit=20 --quiet`

Security & safety rules:
- Reads the OAuth access token strictly in memory from CLOUDSDK_AUTH_ACCESS_TOKEN_FILE
  (or `gcloud auth print-access-token` fallback) and NEVER prints, logs, or passes it on CLI.
- Sends Authorization headers only to firebase.googleapis.com, firebasehosting.googleapis.com,
  and upload-firebasehosting.googleapis.com with x-goog-user-project set to the target project.
- Never deploys to or overwrites a project's default site (`site_id == project_id`).
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


ROOT_DIR = Path(__file__).resolve().parent.parent
PUBLIC_DIR = ROOT_DIR / "public"
BASE_SITE_ID_CANDIDATES = [
    "keycraft-studio",
    "keycraft-typing-studio",
    "keycraft-studio-tutor",
    "keycraft-tutor-app",
]


def _get_access_token() -> str:
    token_file = os.environ.get("CLOUDSDK_AUTH_ACCESS_TOKEN_FILE", "").strip()
    if token_file and os.path.exists(token_file):
        with open(token_file, "r", encoding="utf-8") as fh:
            tok = fh.read().strip()
        if tok:
            return tok
    tok = subprocess.check_output(
        ["gcloud", "--quiet", "auth", "print-access-token"],
        text=True,
    ).strip()
    if not tok:
        raise RuntimeError("Unable to obtain GCP access token in memory.")
    return tok


def _discover_candidate_projects() -> List[str]:
    candidates: List[str] = []

    def _add(pid: str) -> None:
        cleaned = pid.strip()
        if cleaned and cleaned != "(unset)" and cleaned not in candidates:
            candidates.append(cleaned)

    # 1. Explicit env override
    env_pid = os.environ.get("FIREBASE_PROJECT_ID", "")
    _add(env_pid)

    # 2. Active gcloud config project
    try:
        proc = subprocess.run(
            ["gcloud", "--quiet", "config", "get", "project"],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode == 0:
            _add(proc.stdout)
    except Exception:
        pass

    # 3. .firebaserc (default -> production)
    fb_rc = ROOT_DIR / ".firebaserc"
    if fb_rc.exists():
        try:
            rc_data = json.loads(fb_rc.read_text(encoding="utf-8")).get("projects", {})
            _add(str(rc_data.get("default", "")))
            _add(str(rc_data.get("production", "")))
        except (OSError, ValueError):
            pass

    # 4. Accessible ACTIVE projects for the currently signed-in account
    try:
        proc = subprocess.run(
            [
                "gcloud",
                "--quiet",
                "projects",
                "list",
                "--filter=lifecycleState:ACTIVE",
                "--format=value(projectId)",
                "--limit=20",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                _add(line)
    except Exception:
        pass

    return candidates


def _api_request(
    method: str,
    url: str,
    token: str,
    project_id: str,
    payload: Optional[Dict[str, Any]] = None,
    raw_bytes: Optional[bytes] = None,
    content_type: str = "application/json",
    timeout: int = 30,
) -> Tuple[int, Dict[str, Any]]:
    data = raw_bytes
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token}",
        "x-goog-user-project": project_id,
    }
    if data is not None:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace").strip()
            return resp.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            err_json = json.loads(body)
        except json.JSONDecodeError:
            err_json = {"raw_error": body[:500]}
        return exc.code, err_json


def _is_starter_tier_project(project_id: str) -> bool:
    try:
        proc = subprocess.run(
            [
                "gcloud",
                "resource-manager",
                "tags",
                "bindings",
                "list",
                f"--parent=//cloudresourcemanager.googleapis.com/projects/{project_id}",
                "--effective",
                "--filter=namespacedTagValue=google/system:managedBy/GCP-SaaS",
                "--format=value(namespacedTagValue)",
                "--quiet",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        return proc.returncode == 0 and bool(proc.stdout.strip())
    except Exception:
        return False


def _ensure_firebase_project(project_id: str, token: str, enable_apis: bool = True) -> Tuple[bool, str]:
    status, data = _api_request(
        "GET",
        f"https://firebase.googleapis.com/v1beta1/projects/{project_id}",
        token,
        project_id,
    )
    if status == 200 and data.get("state") == "ACTIVE":
        return True, "already_active"

    # Attempt enabling APIs only for non-Starter-Tier projects when needed
    if status in (403, 404) and enable_apis and not _is_starter_tier_project(project_id):
        msg = data.get("error", {}).get("message", "")
        if status == 403 and ("has not been used" in msg or "is disabled" in msg):
            proc = subprocess.run(
                [
                    "gcloud",
                    "--quiet",
                    "services",
                    "enable",
                    "firebase.googleapis.com",
                    "firebasehosting.googleapis.com",
                    f"--project={project_id}",
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if proc.returncode != 0:
                return False, f"services enable failed: {(proc.stderr or proc.stdout).strip()[:300]}"
            status, data = _api_request(
                "GET",
                f"https://firebase.googleapis.com/v1beta1/projects/{project_id}",
                token,
                project_id,
            )
            if status == 200 and data.get("state") == "ACTIVE":
                return True, "enabled_and_active"

    if status == 404:
        add_status, add_data = _api_request(
            "POST",
            f"https://firebase.googleapis.com/v1beta1/projects/{project_id}:addFirebase",
            token,
            project_id,
            payload={},
        )
        if add_status not in (200, 201):
            msg = add_data.get("error", {}).get("message", str(add_data))
            return False, f"addFirebase HTTP {add_status}: {msg[:300]}"

        op_name = add_data.get("name", "")
        deadline = time.time() + 60.0
        while op_name and time.time() < deadline:
            poll_status, poll_data = _api_request(
                "GET",
                f"https://firebase.googleapis.com/v1beta1/{op_name}",
                token,
                project_id,
            )
            if poll_status == 200 and poll_data.get("done"):
                if "error" in poll_data:
                    return False, f"addFirebase LRO error: {poll_data['error'].get('message', '')[:300]}"
                return True, "activated"
            time.sleep(2.5)
        return False, "addFirebase LRO timed out after 60s"

    msg = data.get("error", {}).get("message", str(data))
    return False, f"firebase project GET HTTP {status}: {msg[:300]}"


def _site_candidates(project_id: str) -> List[str]:
    short_hash = hashlib.sha256(project_id.encode("utf-8")).hexdigest()[:6]
    explicit_site = os.environ.get("FIREBASE_SITE_ID", "").strip()
    cands = ([explicit_site] if explicit_site else []) + list(BASE_SITE_ID_CANDIDATES)
    cands.append(f"keycraft-studio-{short_hash}")
    return cands


def _ensure_site(project_id: str, token: str) -> Tuple[str, str, bool]:
    """Return (site_id, default_url, created_new). Refuses to overwrite site_id == project_id."""
    status, data = _api_request(
        "GET",
        f"https://firebasehosting.googleapis.com/v1beta1/projects/{project_id}/sites",
        token,
        project_id,
    )
    if status != 200:
        msg = data.get("error", {}).get("message", str(data))
        raise RuntimeError(f"List sites failed on {project_id} (HTTP {status}): {msg[:300]}")

    existing_sites = {
        s.get("name", "").rsplit("/", 1)[-1]: s
        for s in data.get("sites", [])
    }
    candidates = _site_candidates(project_id)

    for cand in candidates:
        if cand in existing_sites:
            if cand == project_id:
                raise RuntimeError(f"Refusing to deploy to default site '{project_id}'")
            default_url = existing_sites[cand].get("defaultUrl") or f"https://{cand}.web.app"
            return cand, default_url, False

    last_err = ""
    for cand in candidates:
        if cand == project_id:
            continue
        c_status, c_data = _api_request(
            "POST",
            f"https://firebasehosting.googleapis.com/v1beta1/projects/{project_id}/sites?siteId={urllib.parse.quote(cand)}",
            token,
            project_id,
            payload={},
        )
        if c_status in (200, 201):
            default_url = c_data.get("defaultUrl") or f"https://{cand}.web.app"
            return cand, default_url, True
        msg = c_data.get("error", {}).get("message", str(c_data))
        last_err = f"{cand}: HTTP {c_status} {msg[:240]}"
        if c_status not in (409, 400):
            break

    raise RuntimeError(f"Could not create Firebase Hosting site on {project_id}: {last_err}")


def _collect_public_files() -> Tuple[Dict[str, str], Dict[str, bytes]]:
    path_to_hash: Dict[str, str] = {}
    hash_to_gz: Dict[str, bytes] = {}
    for file_path in sorted(PUBLIC_DIR.rglob("*")):
        if not file_path.is_file():
            continue
        rel_web = "/" + file_path.relative_to(PUBLIC_DIR).as_posix()
        raw = file_path.read_bytes()
        gz = gzip.compress(raw, mtime=0)
        sha = hashlib.sha256(gz).hexdigest()
        path_to_hash[rel_web] = sha
        hash_to_gz[sha] = gz
    return path_to_hash, hash_to_gz


def _load_serving_config() -> Dict[str, Any]:
    fb_json = ROOT_DIR / "firebase.json"
    if fb_json.exists():
        cfg = json.loads(fb_json.read_text(encoding="utf-8")).get("hosting", {})
        out: Dict[str, Any] = {}
        if "cleanUrls" in cfg:
            out["cleanUrls"] = bool(cfg["cleanUrls"])
        if "trailingSlash" in cfg:
            out["trailingSlashBehavior"] = "ADD" if cfg["trailingSlash"] else "REMOVE"
        if "headers" in cfg:
            out["headers"] = cfg["headers"]
        return out
    return {
        "cleanUrls": True,
        "trailingSlashBehavior": "REMOVE",
        "headers": [
            {
                "glob": "**",
                "headers": {
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "SAMEORIGIN",
                    "Referrer-Policy": "strict-origin-when-cross-origin",
                },
            }
        ],
    }


def main() -> int:
    token = _get_access_token()
    notes: List[str] = []
    candidates = _discover_candidate_projects()
    if not candidates:
        raise RuntimeError("No accessible GCP projects found for the active gcloud account.")

    project_id = ""
    for cand in candidates:
        ok, reason = _ensure_firebase_project(cand, token, enable_apis=True)
        if ok:
            project_id = cand
            notes.append(f"Selected project {cand} ({reason}).")
            break
        notes.append(f"Skipped {cand} ({reason}).")

    if not project_id:
        raise RuntimeError("No usable Firebase Hosting project found. Details: " + " | ".join(notes))

    site_id, default_url, created_site = _ensure_site(project_id, token)
    if site_id == project_id:
        raise RuntimeError(f"Refusing to deploy to default site '{project_id}'")

    raw_cfg = _load_serving_config()
    rest_headers = []
    for h in raw_cfg.get("headers", []):
        if isinstance(h.get("headers"), list):
            hdr_dict = {item["key"]: item["value"] for item in h["headers"]}
        else:
            hdr_dict = dict(h.get("headers", {}))
        rest_headers.append({"glob": h.get("glob") or h.get("source", "**"), "headers": hdr_dict})
    serving_cfg = {
        "cleanUrls": raw_cfg.get("cleanUrls", True),
        "trailingSlashBehavior": raw_cfg.get("trailingSlashBehavior", "REMOVE"),
        "headers": rest_headers,
    }

    # 1. Create Version
    v_status, v_data = _api_request(
        "POST",
        f"https://firebasehosting.googleapis.com/v1beta1/sites/{site_id}/versions",
        token,
        project_id,
        payload={"config": serving_cfg},
    )
    if v_status not in (200, 201):
        raise RuntimeError(f"CreateVersion failed (HTTP {v_status}): {json.dumps(v_data)[:400]}")
    version_name = v_data["name"]

    # 2. Populate Files
    path_to_hash, hash_to_gz = _collect_public_files()
    p_status, p_data = _api_request(
        "POST",
        f"https://firebasehosting.googleapis.com/v1beta1/{version_name}:populateFiles",
        token,
        project_id,
        payload={"files": path_to_hash},
    )
    if p_status not in (200, 201):
        raise RuntimeError(f"populateFiles failed (HTTP {p_status}): {json.dumps(p_data)[:400]}")

    upload_url = p_data.get("uploadUrl", "")
    required_hashes = list(p_data.get("uploadRequiredHashes", []))

    # 3. Upload Required Gzipped Blobs
    for h in required_hashes:
        gz_bytes = hash_to_gz[h]
        u_status, u_data = _api_request(
            "POST",
            f"{upload_url}/{h}",
            token,
            project_id,
            raw_bytes=gz_bytes,
            content_type="application/octet-stream",
            timeout=60,
        )
        if u_status not in (200, 201):
            raise RuntimeError(f"File upload failed for hash {h[:12]} (HTTP {u_status}): {json.dumps(u_data)[:400]}")

    # 4. Finalize Version
    f_status, f_data = _api_request(
        "PATCH",
        f"https://firebasehosting.googleapis.com/v1beta1/{version_name}?updateMask=status",
        token,
        project_id,
        payload={"status": "FINALIZED"},
    )
    if f_status not in (200, 201):
        raise RuntimeError(f"Finalize version failed (HTTP {f_status}): {json.dumps(f_data)[:400]}")

    # 5. Create Release
    rel_url = (
        f"https://firebasehosting.googleapis.com/v1beta1/sites/{site_id}/releases"
        f"?versionName={urllib.parse.quote(version_name, safe='')}"
    )
    r_status, r_data = _api_request(
        "POST",
        rel_url,
        token,
        project_id,
        payload={"message": "Deploy KeyCraft Studio production webapp"},
    )
    if r_status not in (200, 201):
        raise RuntimeError(f"Create release failed (HTTP {r_status}): {json.dumps(r_data)[:400]}")

    result = {
        "project_id": project_id,
        "site_id": site_id,
        "created_new_site": created_site,
        "default_url": default_url,
        "firebaseapp_url": f"https://{site_id}.firebaseapp.com",
        "version_name": version_name,
        "release_name": r_data.get("name", ""),
        "uploaded_files": sorted(path_to_hash.keys()),
        "uploaded_blobs_count": len(required_hashes),
        "notes": notes,
    }
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)

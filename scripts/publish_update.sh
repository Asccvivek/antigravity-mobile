#!/usr/bin/env bash
# ==============================================================================
# Antigravity Mobile - Continuous Cross-Platform Publishing & Sync Pipeline
# Copyright (c) 2026 Vivek Debnath. All rights reserved.
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$APP_DIR"

echo "=========================================================="
echo "🚀 Antigravity Mobile - Release & Verification Pipeline"
echo "=========================================================="

# 1. Run Automated Verification Test Suite
echo "--> [1/4] Running Comprehensive Verification & Security Audit..."
python3 "$APP_DIR/test_suite.py"

# 2. Check Git Cleanliness & Secrets
echo "--> [2/4] Verifying Git Hygiene & Security Filters..."
if git status --porcelain | grep -E '\.env$|\.cloudflared|\.key$|\.pem$|\.log$|uploads/' >/dev/null; then
  echo "❌ Error: Sensitive or binary files detected in git staging! Check .gitignore."
  exit 1
fi

COMMIT_MSG="${1:-"Update Antigravity Mobile implementation & enhancements"}"
TAG_NAME="${2:-}"

# 3. Stage and Commit
echo "--> [3/4] Staging changes and committing..."
git add .
if git diff-index --quiet HEAD -- 2>/dev/null; then
  echo "ℹ️  No changes to commit in repository."
else
  git commit -m "$COMMIT_MSG"
  echo "✓ Committed: $COMMIT_MSG"
fi

# 4. Push to GitHub
echo "--> [4/4] Pushing changes to remote GitHub repository..."
git push origin main

if [[ -n "$TAG_NAME" ]]; then
  echo "Tagging release $TAG_NAME..."
  git tag -a "$TAG_NAME" -m "Release $TAG_NAME"
  git push origin "$TAG_NAME"
  gh release create "$TAG_NAME" --title "Antigravity Mobile $TAG_NAME" --notes "$COMMIT_MSG" || true
fi

echo ""
echo "=========================================================="
echo "✅ Code successfully synchronized to GitHub!"
echo "Repository: https://github.com/Asccvivek/antigravity-mobile"
echo "=========================================================="

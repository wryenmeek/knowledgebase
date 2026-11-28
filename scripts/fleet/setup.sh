#!/bin/bash
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

# Setup script for fleet orchestration scripts
set -e

echo "🔧 Setting up fleet orchestration scripts..."
echo ""

# Check for Bun
if command -v bun &> /dev/null; then
  echo "✅ Bun found: $(bun --version)"
else
  echo "❌ Bun not found."
  echo "   Install Bun manually from https://bun.sh/docs/installation and re-run this script."
  exit 1
fi

echo ""

# Install dependencies
echo "📦 Installing dependencies..."
bun install
echo "✅ Dependencies installed."

echo ""

# Bun auto-loads .env for `bun run` and `bun test`, so credentials must not live in .env files here.
echo "ℹ️  Bun auto-loads .env files (including for bun test). Do not store real credentials in .env;"
echo "   export them in your shell instead."

echo ""
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📋 Next steps (manual):"
echo ""
echo "  1. Export your API keys in the shell (not in a .env file):"
echo "     export JULES_API_KEY=your-key-here"
echo "     export GITHUB_TOKEN=your-token-here"
echo ""
echo "  2. Verify fleet workflows exist in .github/workflows/:"
echo "     - fleet-plan.yml"
echo "     - fleet-dispatch.yml"
echo "     - fleet-merge.yml"
echo ""
echo "  3. Add secrets to your GitHub repo:"
echo "     Settings → Secrets → Actions → New repository secret"
echo "     - JULES_API_KEY"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

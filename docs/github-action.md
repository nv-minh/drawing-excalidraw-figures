# GitHub Action: PR Architecture Diff Bot & Docs Drift Gate

Use `nv-minh/drawing-excalidraw-figures` as a reusable composite GitHub Action (`action.yml`) to:

1. **PR Architecture Diff Bot (`mode: pr-diff`)** — Automatically discover changed SQL, Docker Compose, Kubernetes, GitHub Actions, Prisma, OpenAPI, Terraform, and Excalidraw spec files on pull requests, generate visual architecture diff diagrams, and maintain a single sticky PR comment (`<!-- ve-pr-diff-bot -->`).
2. **Docs Diagram Drift Gate (`mode: docs-check`)** — Fail CI with line-level annotations whenever embedded `excalidraw` / `mermaid` Markdown blocks drift out of sync with their rendered assets.

---

## 1. PR Architecture Diff Bot (`on: pull_request`)

Copy this workflow into `.github/workflows/arch-diff.yml`:

```yaml
name: Architecture Diff Bot

on:
  pull_request:
    types: [opened, synchronize, reopened]

permissions:
  contents: read
  pull-requests: write

jobs:
  arch-diff:
    name: Architecture Diff
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v5
        with:
          fetch-depth: 0

      - name: Run Architecture Diff Bot
        id: diff
        uses: nv-minh/drawing-excalidraw-figures@main
        with:
          mode: 'pr-diff'
          render: 'true'           # set 'false' for pure-Python Markdown-only diffs (seconds)
          style: 'clean'
          hide-unchanged: 'false'
          post-comment: 'true'
          github-token: ${{ secrets.GITHUB_TOKEN }}

      - name: Upload diff diagrams
        if: ${{ steps.diff.outputs.has-changes == 'true' }}
        uses: actions/upload-artifact@v4
        with:
          name: architecture-diffs
          path: ${{ steps.diff.outputs.out-dir }}
```

### How it behaves

- **Fast pure-Python default (`render: 'false'`)**: Runs in seconds with zero browser installation, writing schema-valid Excalidraw diff JSON specs and posting a crisp Markdown summary table + per-file `<details open>` diff bullets.
- **Rendered diagrams (`render: 'true'`)**: Installs Playwright Chromium (cached by Playwright version) and renders every changed file in a **single warm Chromium session** to `<out-dir>/<slug>-diff-{light,dark}.png`, `.svg`, and `.excalidraw`.
- **Sticky PR comment**: Uses `<!-- ve-pr-diff-bot -->` to update its own single comment in-place on each push instead of posting duplicate comments. PRs with no architecture changes receive no comment (and if a later push reverts architecture changes, any existing bot comment is updated cleanly).
- **Light/Dark `<picture>` previews in PR comments**: If you publish the rendered PNGs to a public HTTPS bucket, GitHub Pages, or raw branch URL, pass `image-url-prefix: 'https://...'` and the comment will automatically include dark/light `<picture>` tags.

---

## 2. Docs Diagram Drift Gate (`mode: docs-check`)

Copy this workflow into `.github/workflows/docs-drift.yml` to enforce `ve.py --sync-md --check` in CI (100% pure Python, no Chromium needed):

```yaml
name: Docs Diagram Drift Gate

on:
  push:
    branches: [main]
  pull_request:

permissions:
  contents: read

jobs:
  docs-check:
    name: Verify Synced Markdown Diagrams
    runs-on: ubuntu-latest
    steps:
      - name: Checkout repository
        uses: actions/checkout@v5

      - name: Check Markdown diagram sync
        uses: nv-minh/drawing-excalidraw-figures@main
        with:
          mode: 'docs-check'
          md-paths: |
            README.md
            docs/**/*.md
          include-mermaid: 'false'
          post-comment: 'false'
```

When a fenced `excalidraw` / `ve` (or opted-in `mermaid`) block has been edited without re-running `ve.py --sync-md`, the step exits `1` and emits line-level `::error` annotations directly on the pull request diff.

---

## 3. Combined Mode (`mode: both`)

Run both the PR Architecture Diff Bot and Docs Diagram Drift Gate in one job:

```yaml
- uses: nv-minh/drawing-excalidraw-figures@main
  with:
    mode: 'both'
    md-paths: 'README.md docs/**/*.md'
    render: 'false'
    post-comment: 'true'
```

---

## Auto-Discovered Architecture Files

In `pr-diff` and `both` modes, `scripts/ve_pr_bot.py` automatically detects Added (`A`), Modified (`M`), Deleted (`D`), and Renamed (`R`) files matching:

| Pattern / Signal | Format |
| --- | --- |
| `*.sql`, `*.ddl` | `sql` (ERD diff) |
| `docker-compose*.yml\|yaml`, `compose*.yml\|yaml` | `compose` |
| `k8s/**/*.yml\|yaml`, `deploy/**/*.yml\|yaml`, `manifests/**/*.yml\|yaml`, or any YAML containing `apiVersion:` + `kind:` | `k8s` |
| `.github/workflows/*.yml\|yaml` | `gha` |
| `*.prisma`, `**/schema.prisma` | `prisma` |
| `openapi*.json\|yml\|yaml`, `swagger*.json\|yml\|yaml` | `openapi` |
| `*.tf` | `terraform` |
| `*.ve.json`, `diagrams/*.json` | `spec` |
| Extra user globs via `patterns` / `--patterns` | auto-detected |

Unrelated files (application source code, `README.txt`, lockfiles, etc.) are ignored automatically.

---

## Inputs & Outputs

### Inputs

| Input | Default | Description |
| --- | --- | --- |
| `mode` | `'pr-diff'` | `'pr-diff'`, `'docs-check'`, or `'both'`. |
| `base-ref` | `''` | Base git ref (auto-defaults to PR base SHA, `origin/<base_ref>`, or `HEAD~1`). |
| `head-ref` | `'HEAD'` | Head git ref. |
| `out-dir` | `'.ve-pr-diffs'` | Directory for generated diff specs and rendered PNGs/SVGs (the PR comment file is staged in `$RUNNER_TEMP/ve-pr-comment.md`). |
| `render` | `'false'` | Render diff diagrams to light/dark PNGs + standalone SVGs via Playwright Chromium. |
| `style` | `''` | Style override: `sketch`, `clean`, `blueprint`, `modern-saas`, `whiteboard`, `polished`, `hatch`, or `colorful`. |
| `palette` | `''` | Built-in palette (`default`, `warm`, `slate`, `ocean`, `pastel`) or JSON file path. |
| `hide-unchanged` | `'false'` | Omit unchanged nodes from diff diagrams while keeping changed-edge neighbors. |
| `max-files` | `'10'` | Maximum changed architecture files to process per PR. |
| `patterns` | `''` | Extra comma- or newline-separated glob patterns for discovery. |
| `image-url-prefix` | `''` | Public HTTPS base URL prefix for `<picture>` tags inside PR comments. |
| `md-paths` | `''` | Space-, comma-, or newline-separated Markdown paths/globs for `docs-check`. |
| `include-mermaid` | `'false'` | Include plain ```` ```mermaid ```` blocks during `docs-check`. |
| `post-comment` | `'true'` | Upsert sticky `<!-- ve-pr-diff-bot -->` PR comment on pull requests. |
| `github-token` | `${{ github.token }}` | Token for posting/updating PR comments (`pull-requests: write`). |

### Outputs

| Output | Description |
| --- | --- |
| `has-changes` | `'true'` if at least one architecture file had structural changes, else `'false'`. |
| `has-docs-drift` | `'true'` if `docs-check` detected out-of-sync diagrams or errors, else `'false'`. |
| `comment-path` | Path to the generated PR comment Markdown file (written under `$RUNNER_TEMP`). |
| `out-dir` | Resolved output directory path. |
| `changed-count` | Count of changed architecture files with structural diffs. |

---

## Local CLI Usage

Run the exact same engine locally before opening a PR:

```bash
# Preview architecture diffs between main and HEAD (fast pure-Python)
python3 scripts/ve_pr_bot.py --mode pr-diff --base main --head HEAD --out .ve-pr-diffs --comment-out .ve-pr-diffs/pr-comment.md

# Render light/dark PNGs + standalone SVGs and print structured JSON
python3 scripts/ve_pr_bot.py --mode pr-diff --base main --head HEAD --render --style clean --json

# Check Markdown docs for diagram drift
python3 scripts/ve_pr_bot.py --mode docs-check --md-paths README.md "docs/**/*.md"
```

---

## Security Notes

- **No shell injection in `action.yml`**: Every action input and GitHub event field is passed exclusively through step `env:` variables — never interpolated via `${{ inputs.* }}` or `${{ github.event.* }}` inside `run:` or `script:` blocks.
- **Symlink & working-tree hardening**: `ve_pr_bot.py` validates `out-dir`, `comment-out`, and `md-paths` via `os.lstat()` before resolving or creating directories, rejects symlinks inside the repository working tree, and writes comment/JSON outputs atomically. In CI, `action.yml` writes the PR comment to `$RUNNER_TEMP/ve-pr-comment.md` outside the untrusted PR checkout.
- **Bot-scoped sticky comments & fork-PR safety**: The `post-comment` step only updates comments authored by `github-actions[bot]` (or another `Bot` account) to prevent sticky-comment hijacking. On **forked pull requests** where GitHub provides a read-only `GITHUB_TOKEN`, HTTP `403 Forbidden` responses on comment creation/update are caught and logged via `core.warning(...)` instead of failing the workflow — diff results remain visible in the Job Summary and uploaded artifacts.
- **Supply-chain SHA pinning**: For production repositories, pin both this action (`nv-minh/drawing-excalidraw-figures@<full-40-char-commit-sha>`) and upstream workflow actions (`actions/checkout`, `actions/upload-artifact`) to full commit SHAs (e.g. via Dependabot or Renovate) rather than floating tags or branches.
- **Hardened git execution**: `ve_pr_bot.py` runs `git` strictly with `shell=False`, computes `git merge-base` for accurate PR diffs, and validates all git refs and paths to block option injection (`-flag`), control/NUL bytes, whitespace, revspec injection (`..`), and path traversal.
- **Escaped PR comments**: Filenames, titles, node labels, and edge changes are HTML- and Markdown-escaped (including `|` escaping for GFM tables and a 60,000-character truncation guard), and `image-url-prefix` rejects unsafe URL schemes (`javascript:`, `data:`, etc.), whitespace, commas, and leading slashes.

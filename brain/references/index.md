# Clanker Reference Library Registry

The Reference Library enables Clanker to study external GitHub repositories (websites, SaaS, dashboards, landing pages, mobile apps, component libraries) as implementation benchmarks without copying code verbatim.

## Storage Hierarchy
- **Physical Root**: `E:\AI\references/`
- **Supported Categories**:
  - `websites`: Complete static and dynamic web properties.
  - `saas`: Multi-tenant web applications and services.
  - `dashboards`: Analytics, admin panels, and data visualizations.
  - `mobile`: Mobile web, PWA, and responsive mobile patterns.
  - `landing-pages`: High-conversion hero layouts and marketing experiences.
  - `components`: Reusable UI element collections and primitives.
  - `animations`: Fluid motion, micro-interactions, and canvas/WebGL experiments.
  - `developer-tools`: Editors, debuggers, CLI tools, and development utilities.
  - `ui-kits`: Themed component kits and design token architectures.

## Intake Workflow
1. **Validation**: Check repository URL and canonical format.
2. **Clone & Isolation**: Clone into `E:\AI\references/<category>/<repo_name>` with depth 1.
3. **Metadata Extraction**: Inspect `package.json`, `README.md`, license, commit hash, branch, languages, and dependencies.
4. **Pattern Analysis**: Identify key layout components, interaction patterns, and architecture structure.
5. **Indexing**: Record metadata in `reference_registry.json` and generate Markdown entry under `brain/references/repositories/`.


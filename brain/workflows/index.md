# Reference-Aware Coding Workflow

## Objective
Enable Clanker and Codex CLI to study vetted design and code patterns from external reference repositories on `E:\AI\references` and apply them to active development tasks without blindly copying code or violating licenses.

## Seven-Step Reference Workflow
1. **Understand Requirements**:
   - Parse the user's design or functional goal (e.g., "Build a responsive dashboard layout with metrics cards and collapsible sidebar").
2. **Search Reference Library**:
   - Query `search_reference_library` across categories (`dashboards`, `components`, `websites`, `mobile`, `animations`, `saas`).
   - Match by category, framework, component keywords, or symbols.
3. **Inspect Reference Source Files**:
   - Invoke `read_reference_file` to review component composition, props, layout grids, or hook implementations in the isolated reference repository.
   - Verify the license and attribution requirements (MIT, Apache-2.0, BSD).
4. **Synthesize Architectural Context**:
   - Call `get_reference_context_for_task` to generate a structural briefing with key patterns and relevant file references.
5. **Formulate Original Implementation**:
   - Design an original solution fitting the active project's tech stack and style guidelines.
   - Do NOT copy code verbatim or copy non-permissive assets.
6. **Delegate to Codex CLI / Autonomous File Edits**:
   - Execute file modifications in the active workspace (`edit_workspace_file`, `write_workspace_file`, or `delegate_to_codex`).
7. **Verify & Live Preview**:
   - Run tests (`run_terminal_command`) and launch the live development server (`host_project`) to verify that the implementation renders correctly.


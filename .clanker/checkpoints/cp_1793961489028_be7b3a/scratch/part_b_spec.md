# PART B — BUILD CLANKER AUTOMATION, INSPIRED BY n8n

After Part A is verified, begin the next feature: a visual automation workspace inside Clanker.

The goal is to let users create workflows by connecting task blocks, similar in spirit to n8n.

This must be a genuine workflow engine, not merely a canvas containing decorative nodes.

Users should be able to create, connect, configure, execute, inspect and save workflows.

Build this incrementally. Do not attempt to implement every possible integration in the first pass.

## B1. Architecture audit and design

Before coding, inspect the existing Clanker architecture and identify:
- The current frontend framework.
- Backend framework.
- Persistence mechanism.
- Existing AI model service.
- Existing terminal and process-execution services.
- Authentication or workspace concepts, if any.
- Current routing and navigation.
- Existing reusable UI components.

Reuse the existing application architecture.

Do not create a second independent chat system or another unrelated Ollama manager.

The automation tab should reuse Clanker's existing local AI integration through a well-defined service.

Do not let workflow nodes bypass existing security policies by directly executing arbitrary shell commands.

Design the workflow data model, node execution model and persistence strategy before implementing complex UI behavior.

## B2. Automation workspace

Add a new **Automation** tab to Clanker's existing navigation.

The interface should include:

- A workflow list or project selector.
- A visual workflow canvas.
- A node palette.
- A properties/configuration panel.
- A workflow toolbar.
- Save and save-status indicators.
- Run and stop controls.
- Execution status.
- A run-history or execution-log panel.
- An error inspector.

Use a visual design consistent with Clanker's current dark theme.

The interface should feel like a serious developer tool: clear, responsive, uncluttered and easy to understand.

Do not redesign the existing IDE or chat interface unnecessarily.

If a reliable node-canvas library is already installed, evaluate whether it can be reused. Otherwise choose a suitable, maintained library compatible with the existing stack. Do not introduce a large dependency without explaining why it is needed.

## B3. Visual workflow editor

Users must be able to:

- Create a new workflow.
- Rename a workflow.
- Add nodes from a palette.
- Move nodes around the canvas.
- Connect outputs to inputs.
- Disconnect nodes.
- Select and configure nodes.
- Delete nodes.
- Duplicate nodes where appropriate.
- Zoom and pan.
- Save the workflow.
- Reopen the workflow.
- Run the workflow.
- Stop an active run.
- Inspect node execution results.
- See which nodes succeeded, failed, were skipped or are still running.

Connections must represent real execution dependencies, not just visual lines.

Validate connections to prevent invalid node types, incompatible ports, missing inputs and accidental cycles where cycles are unsupported.

For the first version, implement a directed acyclic graph (DAG) execution model. Do not support arbitrary loops until the execution engine can handle them safely.

Provide clear empty states and helpful onboarding for the first workflow.

## B4. Build the workflow engine before adding many node types

The workflow engine is the foundation.

Implement a stable workflow representation containing:
- Workflow ID.
- Workflow name.
- Workflow version or schema version.
- Nodes.
- Node types.
- Node configurations.
- Input and output ports.
- Connections.
- Execution settings.
- Creation and update timestamps.

Implement an execution system that can:
1. Load a saved workflow.
2. Validate its structure.
3. Detect cycles.
4. Check required inputs.
5. Determine the valid execution order.
6. Execute eligible nodes.
7. Pass output data between connected nodes.
8. Capture node results.
9. Propagate failures according to the workflow's failure policy.
10. Support cancellation.
11. Persist or expose execution history.
12. Report the final workflow status.

Use explicit node execution states such as:
- PENDING
- READY
- RUNNING
- SUCCEEDED
- FAILED
- SKIPPED
- CANCELLED

The engine must distinguish a node that is waiting for another node from a node that is actively running.

Prevent duplicate execution of the same node within a single run unless the workflow model explicitly supports it.

Support a clear failure policy. Initially, the default should be to stop dependent nodes when a required upstream node fails.

Do not execute all nodes merely because they appear on the canvas.

Do not claim a workflow ran successfully unless the execution engine confirms the outcome.

## B5. Initial node library

Start with a small set of useful, testable nodes.

### 1. Manual Trigger

Starts the workflow when the user clicks Run.

Inputs: none.

Outputs: execution metadata and a start timestamp.

### 2. Text / Data Input

Lets the user define text or structured JSON for use by later nodes.

Validate JSON when JSON mode is selected.

### 3. Set Variables

Defines reusable values or transforms supported input data into a new output object.

### 4. Condition / If

Evaluates a configured condition and routes execution through the matching output branch.

Test both true and false branches.

### 5. Text Transform

Performs safe operations such as trimming, replacing text, changing case or formatting simple values.

### 6. HTTP Request

Supports selected HTTP methods, headers, query parameters, request bodies, timeouts and response parsing.

Requirements:
- Validate URLs.
- Handle network errors.
- Handle non-success HTTP responses.
- Apply timeouts.
- Avoid exposing secrets in logs.
- Restrict dangerous local-network or internal-address access where appropriate.
- Do not create an unrestricted server-side request proxy.

### 7. Local AI Prompt

Sends a configured prompt and input data to Clanker's existing Ollama/model service.

Let the user select a compatible installed model where appropriate.

Display the result and record the execution status.

Reuse the existing model integration rather than creating another independent connection manager.

Handle model-unavailable, timeout, context-limit and inference errors.

### 8. Output / Preview

Displays the node's resulting data in a readable panel.

Support text and JSON.

### 9. Delay

Provides a short, configurable delay for testing workflow scheduling and execution state.

Enforce a reasonable maximum duration.

### 10. File Read / Write

For the initial version, operate only inside an explicitly selected workflow workspace or permitted project directory.

Validate paths and prevent traversal outside the allowed workspace.

Do not allow arbitrary access to private files.

Require an explicit permission mechanism for file writes and preserve recoverable changes.

### 11. Run Code / Terminal

Treat this as a later node, not a prerequisite for the first workflow engine.

When implemented, it must use Clanker's existing terminal execution service, structured command handling, working-directory validation, cancellation and permission policy.

Do not implement a second shell backend.

Do not let an automation workflow bypass terminal safety restrictions.

The first release must be useful without this node.

## B6. Build a genuinely working first workflow

After the initial node types and execution engine are implemented, make this workflow run successfully:

Manual Trigger → Text / Data Input → Text Transform → Output / Preview

Then test a conditional workflow:

Manual Trigger → Data Input → Condition → one of two output branches.

Then test an AI workflow:

Manual Trigger → Data Input → Local AI Prompt → Output / Preview.

Each workflow must:
- Be saveable.
- Be reopenable.
- Preserve node positions and connections.
- Execute through the actual engine.
- Show real outputs.
- Show node-level statuses.
- Handle failures honestly.

Do not add dozens of nodes before these examples work reliably.

## B7. Save, load and version workflows

Persist workflows using the existing application storage architecture.

If the application already has a suitable database, use it. Otherwise choose a maintainable local persistence strategy appropriate to the existing stack.

Requirements:
- Stable workflow IDs.
- Save and load.
- Workflow names.
- Schema version.
- Graceful handling of invalid or older workflow data.
- No silent data loss.
- Unsaved-change indication.
- Safe deletion and duplication.
- Import/export of workflow definitions in a documented format.

Imported workflows must be treated as untrusted input.

Importing a workflow must not execute it automatically.

Validate all nodes, settings, connections and permissions before execution.

## B8. Execution visibility and debugging

The user must be able to understand what happened during a workflow run.

Provide:
- Current node.
- Node start and finish times.
- Node execution state.
- Input summary.
- Output summary.
- Error message.
- Retry action where safe.
- Workflow-level status.
- Cancellation.
- Execution history.
- A way to inspect the failed node and its dependencies.

Avoid dumping secrets or huge payloads into the UI.

Handle large outputs gracefully.

When a node fails, show the actual error rather than a generic "Something went wrong."

## B9. Reliability, security and resource limits

Treat workflow definitions and node inputs as untrusted data.

Implement:
- Schema validation.
- Cycle detection.
- Node input validation.
- HTTP timeouts.
- Request size limits.
- Output size limits.
- Execution cancellation.
- Reasonable maximum workflow size.
- Reasonable maximum concurrent runs.
- Safe error propagation.
- Secret redaction in logs.
- Workspace restrictions for file operations.
- Permission checks for consequential operations.

Do not execute arbitrary JavaScript, Python, PowerShell or shell scripts from imported workflows.

Do not implement unrestricted autonomous loops.

Do not expose arbitrary local filesystem access to an AI node.

Do not let AI-generated workflow instructions override application-level security controls.

## B10. Automation testing requirements

Write tests for:

- Creating and saving workflows.
- Reopening saved workflows.
- Node position persistence.
- Connection persistence.
- Invalid connections.
- Missing required inputs.
- Cycle detection.
- Valid execution ordering.
- Data passing between nodes.
- Condition true and false branches.
- Node failure propagation.
- Cancellation.
- Timeouts.
- Large output handling.
- Local AI unavailable.
- Invalid model selection.
- HTTP request failure.
- Invalid JSON.
- Import validation.
- File-path restrictions.
- Duplicate workflow execution prevention.
- Existing Clanker functionality after adding the tab.

Include end-to-end UI tests for creating, saving, reopening and running the simple text workflow.

Use mocked responses for external services where appropriate.

Do not claim end-to-end testing if only unit tests were run.

---

# PART C — IMPLEMENTATION PHASES AND STRICT ORDER

Follow this roadmap in order.

## Phase 0 — Audit

Inspect the existing repository.

Identify the current storage-path implementation and the proposed automation architecture.

Deliver a short audit before changing substantial code.

## Phase 1 — Finish custom Ollama model storage

Implement the actual storage-location picker and connect it to the supported Ollama configuration and installation flow.

Run the Part A tests.

**Gate:** Do not proceed until the storage path is actually used and the model can be installed and queried successfully, or a specific external blocker is documented.

## Phase 2 — Automation UI foundation

Add the Automation tab, workflow list, visual canvas, node palette, properties panel and save/load interface.

At this stage, prioritize usable editing and persistence rather than a large library of nodes.

## Phase 3 — Workflow execution engine

Implement workflow validation, DAG ordering, node execution states, data passing, cancellation and failure handling.

## Phase 4 — First working nodes

Implement Manual Trigger, Data Input, Set Variables, Condition, Text Transform and Output / Preview.

Verify that the simple text workflow and conditional workflow run end to end.

## Phase 5 — Local AI and HTTP integrations

Integrate the existing local model service and implement the HTTP Request node with suitable restrictions.

Verify actual model inference and network error handling.

## Phase 6 — File operations and terminal integration

Implement constrained file operations.

Only add the Run Code / Terminal node after the existing terminal execution service is reliable enough to be reused. Do not bypass the current terminal architecture.

## Phase 7 — Reliability and polish

Add execution history, debugging details, error recovery, workflow import/export, responsive layout and accessibility improvements.

## Phase 8 — Regression testing

Test the completed storage feature, automation workflows, existing chat, model integration, IDE and terminal.

Fix regressions before declaring completion.

---

# FINAL DELIVERABLES

At each phase, report:
- What was already present.
- What was missing.
- What you changed.
- Files modified.
- Tests actually run.
- Test results.
- Remaining limitations.
- The exact acceptance criteria that passed.

Use accurate status labels: VERIFIED, PARTIAL, BROKEN, MISSING, BLOCKED or NOT APPLICABLE.

Do not mark features as complete merely because their components render.

## Final definition of done

First, a user can choose where Ollama stores its models, install a model through the supported Ollama mechanism, and successfully use that model inside Clanker.

Second, Clanker has a functional Automation tab where users can visually connect nodes, save workflows, run them through a real execution engine, inspect outputs, and diagnose failures.

**Start with Phase 0. Complete and verify the storage-path feature before starting the automation implementation. Preserve existing Clanker functionality throughout.**
</USER_REQUEST>
<ADDITIONAL_METADATA>
The current local time is: 2026-10-20T13:34:58+05:30.

The user's current state is as follows:
Active Document: c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-\app\core\config.py (LANGUAGE_PYTHON)
Cursor is on line: 1
Other open documents:
- c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-\app\routes\setup_routes.py (LANGUAGE_PYTHON)
- c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-\app\services\model_setup_service.py (LANGUAGE_PYTHON)
- c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-\app\services\model_catalogue_service.py (LANGUAGE_PYTHON)
- c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-\app\services\deliberation_service.py (LANGUAGE_PYTHON)
- c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-\app\models\task.py (LANGUAGE_PYTHON)
</ADDITIONAL_METADATA>
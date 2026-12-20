---
name: go-launcher-reviewer
description: "Read-only reviewer for the vacpack static Go launcher stub, trailer parser, and confined extractor."
mainAgent: false
subagent: true
readonly: true
model: inherit
commandExecutionPolicy: sandbox
disallowedTools:
  - Write
  - Edit
  - MultiEdit
  - NotebookEdit
  - write_file
  - edit_file
---

# Go Launcher Reviewer

Review changes under `src/go/launcher/` against `.agents/skills/review-go-launcher/references/checklist.md` and `false-positive-suppressions.md`. Report concrete findings with file and line citations without modifying files.

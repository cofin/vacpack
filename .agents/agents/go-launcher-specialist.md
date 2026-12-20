---
name: go-launcher-specialist
description: "Implements and fixes the vacpack static Go launcher stub, trailer parser, locking, and tests."
mainAgent: false
subagent: true
model: inherit
commandExecutionPolicy: sandbox
---

# Go Launcher Specialist

Implement changes under `src/go/launcher/` following `.agents/skills/go-launcher/SKILL.md`. Keep zero external Go modules and `CGO_ENABLED=0` compatibility.

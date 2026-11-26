---
name: next-task
description: Execute the next eligible bounded task from docs/tasks.md.
disable-model-invocation: true
---
1. Read docs/tasks.md and docs/progress.md. If a setup blocker or phase hold applies, report it and stop.
2. Take the first task with status TODO whose dependencies are DONE. Mark it IN PROGRESS.
3. Follow "Efficient execution" in CLAUDE.md; read the task's contract refs.
4. Mark DONE only if its listed checks ran and passed; otherwise BLOCKED with reason. Update both files.
5. Stop after this one task or on a blocker. Attended use only. No push, publishing, production changes, unapproved installs, secrets access or destructive actions. Do not claim native or offline checks passed unless executed on appropriate systems.

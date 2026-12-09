# AI acceptance on a computer with more free memory (Standard and Lite)

Why: on the development computer (7.7 GB, about 1.1 GB free with a browser and an editor open) the real-inference tests
are declined by the admission check, so they are NOT RUN. They must be run where there is room. Do not force them on a
tight computer and do not close other people's programs to make room.

Computer: Windows 11 x64, 16 GB or more recommended (8 GB for the Lite-only checks), at least 6 GB free before starting.
Files needed (kept outside the repository): `InnovativeOfficeAI-0.1.0-alpha-win64.zip`,
`InnovativeOfficeAI-assistant-qwen3.5-2b.zip`, `InnovativeOfficeAI-assistant-lite-qwen3.5-0.8b.zip` and their SHA-256
values from `reports/lite-build-*.log`.

1. Check each file's SHA-256. Unzip the package, run `Install.ps1 -NoShortcut -Target <folder>`, then
   `Install-Assistant.ps1 -Target <folder>` from each add-on folder (Standard, then Lite). Both must print success.
2. Start the application. Assistant: both models listed "ready"; Model = Auto.
3. Auto, task Summarise with an attached document: answered by Standard ("Answered by Qwen3.5-2B"). Choose Model = Lite and
   repeat: answered by Qwen3.5-0.8B, no substitution note. Choose Lite and task Write: refused with the Lite explanation.
4. Streaming (text appears before the end), Stop mid-answer (the `llama-completion` process ends, memory returns), repeat
   each model three times and record the peak memory in Task Manager's details for `llama-completion.exe`.
5. Low memory (Lite): with a browser holding about half of the RAM of an 8 GB computer, run a Lite answer. It either
   answers or is declined with the explanation. Record which. Never repeat a run that made Windows unresponsive.
6. Substitution: with free memory between Lite's budget and Standard's (about 1.5-2.4 GB free), Auto + Summarise must
   answer with Lite and say Standard did not fit.
7. Offline: with Wi-Fi/Ethernet disabled the answers still work. Record `reports` evidence and screenshots.
8. Also run: `scripts\qa\installed_app_check.ps1 -Exe <folder>\app\InnovativeOfficeAI.exe -Work <empty folder>` and
   `.venv\Scripts\python.exe scripts\packaging\verify_alpha.py <package zip>` (the two real-inference steps run when
   the admission check allows them).
Record every result as PASS, FAIL or NOT RUN with the command and the evidence folder.

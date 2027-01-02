# apps: the product

```
desktop (window)  ->  frontend (page)  ->  backend (service on 127.0.0.1)  ->  worker processes
```

| Folder | What it is for |
|---|---|
| `desktop/ioai_launcher/` | Starts the service and the window on each system; file dialogs, printing, app folders |
| `desktop/native/` | The closed-in editor process around LibreOffice (C++) |
| `backend/config/` | Django settings and addresses |
| `backend/core/` | Settings, Secure Locker, updates, logging, security |
| `backend/engine/` | Documents, PDF, OCR, translation, formulas, templates, recovery |
| `backend/engine/embed/` | The older Windows editor inside the application window ([ADR 0009](../docs/adr/0009-documents-edited-in-the-app-window.md)) |
| `backend/jobs/` | Background jobs and the walls around worker processes |
| `frontend/src/pages/` | One file for each screen |
| `frontend/src/components/` | Parts that the screens are made of: editor, ribbon, PDF, OCR |
| `frontend/src/lib/` | Shared helpers: requests, settings, commands |
| `frontend/src/assets/` | Logo and pictures of the templates |

Files that begin with `mac_` in `backend/engine/` also serve Windows and Ubuntu.

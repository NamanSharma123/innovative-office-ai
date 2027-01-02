# tests

| Folder | What it tests | Needs |
|---|---|---|
| `unit/` | Single functions | Nothing |
| `contract/` | The API against `docs/api/openapi.yaml`, and what the parts expect of each other | Nothing |
| `security/` | Access, paths, walls of the workers, updates | Nothing; some run on one system only |
| `integration/` | Service, database and jobs together | Nothing |
| `engine/` | PDF, OCR, translation, LibreOffice, speed | Tesseract, language files or LibreOffice |
| `native/` | The built application and the editors | `IOAI_TEST_BUNDLE` (Mac) or `IOAI_TEST_OFFICE` |
| `e2e/` | The dashboard in a browser | A browser |
| `performance/` | Work the application must not do | Nothing |

Commands are in [AI.md](../AI.md#4-set-up-run-test). A skipped test says what is missing; it is not a pass. `personal_guard.py` stops every test that would touch a person's own folders. The page's tests lie beside their files in `apps/frontend/src/`.

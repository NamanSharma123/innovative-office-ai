# Scope addendum 002: macro text editing
Version 1.0, 2026-12-07. Source: the product owner's session instruction of 2026-12-07 ("Macro Manager. Macro inspection. Macro creation and editing. Macro preservation."). Recorded by the implementing agent; **the owner should confirm this wording**. It does not edit `PRODUCT-CONTRACT.md`.

## Change to ADDENDUM-001
ADDENDUM-001 section 4 said macro parts are never opened or parsed beyond their container structure, and section 6 held create and edit behind the execution gate. This addendum allows, **as text only**:
- reading, creating and editing LibreOffice Basic modules in OpenDocument (ODT, ODS, ODP) **private working copies**.

## Unchanged
- No macro is executed, recorded or compiled by the application. Execution stays disabled until the ADDENDUM-001 execution gate is met.
- Save-back still requires macro parts byte-identical to the original's, so an edited macro reaches a file only through **Save As** (never replacing an existing file).
- VBA projects (DOCM, XLSM, PPTM) are kept byte for byte and are not opened or parsed.
- Reaching these functions needs a working copy, and working copies need document opening, which stays off until its own gate passes.

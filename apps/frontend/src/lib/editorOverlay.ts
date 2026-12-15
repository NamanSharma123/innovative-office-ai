/**
 * The editing surface is a native window that lies above the page (ADR 0009). Anything the page draws over that
 * area (a menu, the command palette, a confirmation) would end up behind it, so while such a thing is open the
 * editor is hidden and shown again afterwards. The document and its state are kept; only the window is hidden.
 */
import { useEffect } from 'react';

import { apiPost, isNothing } from './api';

let holders = 0;

function tell(open: boolean) {
  // Best effort: with no document open the service ignores it.
  void apiPost('/api/v1/editor/overlay/', isNothing, { body: { open } }).catch(() => undefined);
}

/** Hides the editor while `open` is true. Several overlays may be open at once; it comes back after the last one. */
export function useEditorOverlay(open: boolean): void {
  useEffect(() => {
    if (!open) return;
    holders += 1;
    if (holders === 1) tell(true);
    return () => {
      holders -= 1;
      if (holders === 0) tell(false);
    };
  }, [open]);
}

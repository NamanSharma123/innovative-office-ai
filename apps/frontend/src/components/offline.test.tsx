import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { LicencePanel, ModelPanel, type OfflineState } from './offline';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const state = (changes: Partial<OfflineState>): OfflineState => ({
  installation_id: 'a'.repeat(32), keys_configured: false, editions: {}, models: [], staged_update: null,
  update_can_install: false, update_scheduled: null,
  license: { state: 'none', customer: null, edition: null, expires: null, features: [] }, ...changes,
});

const answer = (body: OfflineState) => vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(
  new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }),
)));

describe('Licence and models', () => {
  it('says that nothing can be accepted without a trusted key', async () => {
    answer(state({}));
    render(<LicencePanel connected />);
    expect(await screen.findByText(/no trusted signing key/)).toBeTruthy();
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Import licence' }).disabled).toBe(true);
  });

  it('shows why an imported licence is not valid', async () => {
    answer(state({ keys_configured: true,
      license: { state: 'expired', customer: null, edition: null, expires: null, features: [] } }));
    render(<LicencePanel connected />);
    expect(await screen.findByText('The licence has expired.')).toBeTruthy();
  });

  it('offers installation only where it can happen', async () => {
    answer(state({ keys_configured: true, staged_update: '0.2.0' }));
    render(<LicencePanel connected />);
    expect(await screen.findByText('0.2.0 (not installed)')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Install when I close the application' })).toBeNull();
    cleanup();
    answer(state({ keys_configured: true, staged_update: '0.2.0', update_can_install: true }));
    render(<LicencePanel connected />);
    expect(await screen.findByRole('button', { name: 'Install when I close the application' })).toBeTruthy();
  });

  it('never claims a model can run', async () => {
    answer(state({ models: [{ id: 'm', name: 'Test pack', task: 'translation', languages: ['en', 'hi'], ram_mb: 99,
      license: 'test', version: '1.0.0', enough_memory: false }] }));
    render(<ModelPanel connected />);
    expect(await screen.findByText(/Test pack 1.0.0/)).toBeTruthy();
    expect(screen.getByText('cannot run in this build')).toBeTruthy();
  });
});

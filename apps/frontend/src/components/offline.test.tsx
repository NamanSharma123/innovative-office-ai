import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { LicencePanel, ModelPanel, type OfflineState } from './offline';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const UPDATE = { version: '0.2.0', size: 300 * 1024 ** 2, notes: 'Faster opening.\nNew templates.' };

const state = (changes: Partial<OfflineState>): OfflineState => ({
  installation_id: 'a'.repeat(32), keys_configured: false, editions: {}, models: [], version: '0.1.0',
  staged_update: null, going_back: false, previous_version: null,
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
    answer(state({ keys_configured: true, staged_update: UPDATE }));
    render(<LicencePanel connected />);
    expect(await screen.findByText('0.2.0 (not installed)')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Install when I close the application' })).toBeNull();
    cleanup();
    answer(state({ keys_configured: true, staged_update: UPDATE, update_can_install: true }));
    render(<LicencePanel connected />);
    expect(await screen.findByRole('button', { name: 'Install when I close the application' })).toBeTruthy();
  });

  it('shows what an update is before it is installed', async () => {
    answer(state({ keys_configured: true, staged_update: UPDATE, update_can_install: true }));
    render(<LicencePanel connected />);
    const preview = await screen.findByRole('region', { name: 'Update preview' });
    expect(preview.textContent).toContain('It replaces version 0.1.0. The package is 300 MB.');
    expect(preview.textContent).toContain('Faster opening.\nNew templates.');
    expect(preview.textContent).toContain('documents and settings stay');
  });

  it('goes back only to a kept version, and not while something waits', async () => {
    answer(state({ previous_version: '0.0.9' }));
    render(<LicencePanel connected />);
    const name = 'Go back to version 0.0.9 when I close the application';
    expect(await screen.findByRole('button', { name })).toBeTruthy();
    cleanup();
    answer(state({ previous_version: '0.0.9', update_scheduled: '0.0.9', going_back: true, staged_update: UPDATE }));
    render(<LicencePanel connected />);
    expect(await screen.findByText('Version 0.0.9 returns when you close the application')).toBeTruthy();
    expect(screen.getByText('0.2.0 (not installed)')).toBeTruthy();
    expect(screen.queryByRole('button', { name })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Install when I close the application' })).toBeNull();
  });

  it('never claims a model can run', async () => {
    answer(state({ models: [{ id: 'm', name: 'Test pack', task: 'translation', languages: ['en', 'hi'], ram_mb: 99,
      license: 'test', version: '1.0.0', enough_memory: false }] }));
    render(<ModelPanel connected />);
    expect(await screen.findByText(/Test pack 1.0.0/)).toBeTruthy();
    expect(screen.getByText('cannot run in this build')).toBeTruthy();
  });
});

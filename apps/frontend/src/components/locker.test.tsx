import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { SingleFile as Locker } from './locker';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const type = (label: RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

describe('Locker', () => {
  it('offers nothing before a file is chosen and warns that a password cannot be recovered', () => {
    render(<Locker />);
    expect(screen.getByText(/forgotten password cannot be recovered/i)).toBeTruthy();
    type(/^Password$/, 'correct horse battery');
    type(/^Password again/, 'correct horse battery');
    expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Save locked copy' }).disabled).toBe(true);
  });

  it('clears the password when switching to unlocking', () => {
    render(<Locker />);
    type(/^Password$/, 'correct horse battery');
    fireEvent.click(screen.getByLabelText('Unlock a file'));
    expect(screen.getByLabelText<HTMLInputElement>(/^Password$/).value).toBe('');
    expect(screen.queryByLabelText(/^Password again/)).toBeNull();
  });
});

it('clears both fields on file selection and after a cancelled save', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => new Response(JSON.stringify(
    path.endsWith('/pick/') ? {selected:true, document:{id:'file', name:'sample.txt'}} : {saved:false, name:null}
  ))));
  render(<Locker />);
  const fill = () => {
    type(/^Password$/, 'synthetic input');
    type(/^Password again/, 'synthetic input');
  };
  const empty = () => {
    expect(screen.getByLabelText<HTMLInputElement>(/^Password$/).value).toBe('');
    expect(screen.getByLabelText<HTMLInputElement>(/^Password again/).value).toBe('');
  };
  fill();
  fireEvent.click(screen.getByText('Choose a file to lock'));
  await screen.findByText('sample.txt');
  empty();
  fill();
  fireEvent.click(screen.getByText('Save locked copy'));
  await screen.findByRole('status', {name:''});
  empty();
});

it('explains a password mismatch and clears the warning after correction', () => {
  render(<Locker />);
  type(/^Password$/, 'temporary test input');
  type(/^Password again/, 'different input');
  expect(screen.getByRole('alert').textContent).toContain('do not match');
  type(/^Password again/, 'temporary test input');
  expect(screen.queryByRole('alert')).toBeNull();
});

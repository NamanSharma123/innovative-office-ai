import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';

import { SingleFile as Locker } from './locker';

afterEach(cleanup);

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

import { expect, test } from 'vitest';

import { passwordStrength } from './password';

test.each([
  ['short', 'Too short'],
  ['aaaaaaaaaaaaaaaa', 'Weak'],
  ['abcdefghijklmnop', 'Weak'],
  ['1234567890', 'Weak'],
  ['abababababababab', 'Weak'],
  ['MyPassword2026!!', 'Weak'],
  ['river lamp 7', 'Fair'],
  ['river lamp orbit kettle', 'Strong'],
  ['नदी दीपक चाँद केतली पहाड़', 'Strong'],
])('%s is %s', (password, label) => {
  expect(passwordStrength(password, 10).label).toBe(label);
});

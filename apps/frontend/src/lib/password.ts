/** A rough guide to how hard a password is to guess, worked out here and never sent anywhere. It advises; the minimum
 *  length is still the only rule. */
export type Strength = { level: 0 | 1 | 2 | 3; label: string; advice: string };

const COMMON = /password|qwerty|letmein|welcome|admin|iloveyou|abc123|123456/i;

/** Characters that repeat the one before, or follow it in order (aaaa, 1234, dcba), add almost nothing. */
function usefulLength(characters: string[]): number {
  let useful = 0;
  let before = NaN;
  for (const character of characters) {
    const code = character.codePointAt(0) ?? 0;
    useful += Math.abs(code - before) <= 1 ? 0.25 : 1;
    before = code;
  }
  return useful;
}

export function passwordStrength(password: string, minimum: number): Strength {
  const characters = Array.from(password);
  if (characters.length < minimum) return { level: 0, label: 'Too short', advice: `Use at least ${minimum} characters.` };
  const length = Math.min(usefulLength(characters), new Set(characters).size * 2);
  const common = COMMON.test(password);
  if (common || length < minimum) {
    return { level: 1, label: 'Weak', advice: common ? 'Avoid common words and number runs.' : 'Avoid repeated or ordered characters.' };
  }
  if (length < 16) return { level: 2, label: 'Fair', advice: 'Add another unrelated word to make it stronger.' };
  return { level: 3, label: 'Strong', advice: 'Hard to guess, if you do not use it anywhere else.' };
}

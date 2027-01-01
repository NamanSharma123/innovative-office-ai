import { passwordStrength } from '../lib/password';

/** Advice beside a new password. The words carry the meaning; the bar only repeats it. */
export function PasswordStrength({ password, minimum }: { password: string; minimum: number }) {
  if (password === '') return null;
  const { level, label, advice } = passwordStrength(password, minimum);
  return (
    <div className="space-y-1">
      <span className="strength-track" role="meter" aria-label="Strength" aria-valuemin={0} aria-valuemax={3}
        aria-valuenow={level} aria-valuetext={label}>
        <span className="strength-fill" style={{ width: `${(level + 1) * 25}%` }} />
      </span>
      <p className="status-note">{label}. {advice}</p>
    </div>
  );
}

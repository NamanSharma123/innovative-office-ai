/** KB below 100 KB (but not for zero), MB below 1 GB, GB from there. A missing value is never shown as zero. */
export function formatSize(bytes: number | null): string {
  if (bytes === null) return 'Unavailable';
  if (bytes > 0 && bytes < 100 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  const megabytes = bytes / 1024 ** 2;
  return megabytes < 1024 ? `${megabytes.toFixed(megabytes < 10 ? 1 : 0)} MB` : `${(megabytes / 1024).toFixed(1)} GB`;
}

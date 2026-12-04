/** MB below 1 GB, GB from there. A missing value is never shown as zero. */
export function formatSize(bytes: number | null): string {
  if (bytes === null) return 'Unavailable';
  const megabytes = bytes / 1024 ** 2;
  return megabytes < 1024 ? `${megabytes.toFixed(megabytes < 10 ? 1 : 0)} MB` : `${(megabytes / 1024).toFixed(1)} GB`;
}

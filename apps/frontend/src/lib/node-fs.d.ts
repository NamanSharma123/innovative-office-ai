// Only the tests read a file from disk (the stylesheet, to check its colours; the path is relative to the project); the application itself never does.
declare module 'node:fs' {
  export function readFileSync(path: string, encoding: 'utf-8'): string;
}

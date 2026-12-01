import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';

export const root = fileURLToPath(new URL('..', import.meta.url));
export const python = resolve(
  root,
  process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python',
);
export function requirePython() {
  if (!existsSync(python)) {
    console.error(
      'Python dependencies are not installed. Run npm run setup first (requires Python 3.11+).',
    );
    process.exit(1);
  }
}

import { spawnSync } from 'node:child_process';
import { python, root, requirePython } from './python.mjs';
requirePython();
const result = spawnSync(
  python,
  ['-m', 'pytest', 'backend/tests', '-q', ...process.argv.slice(2)],
  { cwd: root, stdio: 'inherit' },
);
if (result.error) console.error(result.error.message);
process.exit(result.status ?? 1);

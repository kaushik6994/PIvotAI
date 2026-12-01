import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { resolve } from 'node:path';
import { python, root, requirePython } from './python.mjs';
requirePython();
if (!existsSync(resolve(root, 'frontend/dist/index.html'))) {
  console.error('Build the web application first: npm run build');
  process.exit(1);
}
const child = spawn(
  python,
  [
    '-m',
    'uvicorn',
    'backend.app.main:app',
    '--host',
    '127.0.0.1',
    '--port',
    process.env.PORT || '8000',
  ],
  { cwd: root, stdio: 'inherit' },
);
child.on('error', (error) => {
  console.error(error.message);
  process.exit(1);
});
child.on('exit', (code) => process.exit(code || 0));
process.on('SIGINT', () => child.kill('SIGTERM'));
process.on('SIGTERM', () => child.kill('SIGTERM'));

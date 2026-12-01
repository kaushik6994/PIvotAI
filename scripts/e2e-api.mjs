import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { python, root, requirePython } from './python.mjs';
requirePython();
const testData = mkdtempSync(join(tmpdir(), 'pivotai-browser-'));
const child = spawn(
  python,
  ['-m', 'uvicorn', 'backend.app.main:app', '--host', '127.0.0.1', '--port', '8011'],
  {
    cwd: root,
    stdio: 'inherit',
    env: {
      ...process.env,
      PIVOT_ENV: 'development',
      PIVOT_DATA_DIR: testData,
      PIVOT_API_KEY: '',
      PIVOT_MANAGER_KEY: '',
      AI_API_KEY: '',
    },
  },
);
child.on('error', (error) => {
  console.error(error.message);
  process.exitCode = 1;
});
child.on('exit', (code) => {
  rmSync(testData, { recursive: true, force: true });
  process.exit(code || 0);
});
process.on('SIGINT', () => child.kill('SIGTERM'));
process.on('SIGTERM', () => child.kill('SIGTERM'));

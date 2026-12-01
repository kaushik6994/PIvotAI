import { spawnSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import { python, root } from './python.mjs';

function run(command, args) {
  const result = spawnSync(command, args, { cwd: root, stdio: 'inherit' });
  if (result.error) {
    console.error(result.error.message);
    process.exit(1);
  }
  if (result.status !== 0) process.exit(result.status || 1);
}
if (!existsSync(python)) {
  run(
    process.platform === 'win32' ? 'py' : 'python3',
    process.platform === 'win32' ? ['-3', '-m', 'venv', '.venv'] : ['-m', 'venv', '.venv'],
  );
}
run(python, ['-m', 'pip', 'install', '-r', 'backend/requirements.lock.txt']);
console.log('\nSetup complete. Run npm run dev, then open the local URL printed by Vite.');

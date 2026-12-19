import { readFile } from 'node:fs/promises';
import { createHash } from 'node:crypto';
import path from 'node:path';

// Bind actual desktop checks to the bundled recognizer, including rebuilds
// which retain the same public app version and frontend bytes.
export async function packagedWorkerHash(root = process.cwd()) {
  const bytes = await readFile(path.join(root, 'release/弦间/resources/app/backend/recognizer/recognizer.exe'));
  return createHash('sha256').update(bytes).digest('hex');
}

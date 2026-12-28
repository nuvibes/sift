import { readdirSync, rmSync } from 'node:fs';
import { join } from 'node:path';

/**
 * Take away what earlier runs of this worker left in `base`: Playwright ends a web server on
 * Windows by killing it, and a killed one removes nothing. Never a run's that is still going,
 * since a worker's port is its own and Playwright starts no second server on it. A folder that
 * will not go is said and left for the next run.
 */
export function clearEarlier(base, slot) {
	for (const name of readdirSync(base)) {
		if (!name.startsWith(`sift-e2e-${slot}-`)) continue;
		try {
			rmSync(join(base, name), { recursive: true, force: true });
		} catch (reason) {
			console.error(`e2e/serve.mjs: could not remove ${name}: ${reason}`);
		}
	}
}

import { readdirSync, rmSync } from 'node:fs';
import { join } from 'node:path';

// quirk: Playwright ends a web server on Windows by killing it, so the server tidies nothing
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

/**
 * The unit tests run on the Node.js version `.nvmrc` pins, or say why not and stop
 * (`scripts/lib/node-version.js`, asked by `scripts/unit_on_pinned_node.js` before any test).
 */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import { ANYWAY, nodeVerdict } from '../../../scripts/lib/node-version.js';

const pinned = '22.24.0\n';

describe('the Node.js a unit run is on', () => {
	it('is let through without a word when it is the pinned one', () => {
		expect(nodeVerdict({ running: 'v22.24.0', pinned, env: {} })).toEqual({});
	});

	it.each(['v24.18.0', 'v22.19.0', 'v22.24.1'])('is refused when it is %s', (running) => {
		const { refusal, warning } = nodeVerdict({ running, pinned, env: {} });

		expect(warning).toBeUndefined();
		// Which version this is, which is wanted, how to get it, and the way past.
		expect(refusal).toContain(`Node.js ${running.slice(1)}`);
		expect(refusal).toContain('nvm use 22.24.0');
		expect(refusal).toContain(`${ANYWAY}=1`);
	});

	it('runs on another one when told to, and says so', () => {
		const verdict = nodeVerdict({ running: 'v24.18.0', pinned, env: { [ANYWAY]: '1' } });

		expect(verdict.refusal).toBeUndefined();
		expect(verdict.warning).toContain('24.18.0');
	});

	it.each(['', '0', 'no'])('is still refused when the variable is %j', (said) => {
		const verdict = nodeVerdict({ running: 'v24.18.0', pinned, env: { [ANYWAY]: said } });
		expect(verdict.refusal).toBeDefined();
	});

	it('is asked for by the configuration every unit run reads', () => {
		const config = readFileSync(resolve(process.cwd(), 'vite.config.ts'), 'utf8');
		expect(config).toContain("globalSetup: ['./scripts/unit_on_pinned_node.js']");
	});
});

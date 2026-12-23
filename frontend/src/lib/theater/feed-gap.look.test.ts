/* The gap between feeds is one number: the sum reads the token the stylesheet draws it with. */

import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, expect, it } from 'vitest';

import { FEED_GAP_TOKEN, feedGap } from './fit';

const LIB = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const wall = readFileSync(resolve(LIB, 'components/theater/TheaterWall.svelte'), 'utf8');
const root = document.documentElement;

afterEach(() => root.style.removeProperty(FEED_GAP_TOKEN));

it('is what the token says, in pixels', () => {
	root.style.setProperty(FEED_GAP_TOKEN, '8px');
	expect(feedGap()).toBe(8);
	root.style.setProperty(FEED_GAP_TOKEN, '12px');
	expect(feedGap()).toBe(12);
	root.style.removeProperty(FEED_GAP_TOKEN);
	expect(feedGap()).toBe(0);
});

it('is the token both of the wall rules draw, which app.css holds in pixels', () => {
	const rule = (selector: string) => wall.slice(wall.indexOf(`\n\t${selector} {`)).split('}', 1)[0];
	for (const selector of ['.wall', '.grid'])
		expect(rule(selector), selector).toContain(`\tgap: var(${FEED_GAP_TOKEN});`);

	const app = readFileSync(resolve(LIB, '../app.css'), 'utf8');
	expect(app).toMatch(new RegExp(`\\n\\t${FEED_GAP_TOKEN}: \\d+px;`));
});

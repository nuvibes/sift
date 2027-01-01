import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { styleMeetings } from './lib/style-weights.js';

const FRONTEND = join(dirname(fileURLToPath(import.meta.url)), '..');
const FEWEST_RULES = 3000;

const { rules, meetings } = await styleMeetings(FRONTEND);
if (rules < FEWEST_RULES) {
	console.error(`\nstyle order: only ${rules} styles were read. That is too few to be right.\n`);
	process.exit(1);
}

const undecided = meetings.filter(({ outer, inner }) => outer.weight === inner.weight);
if (undecided.length > 0) {
	console.error(
		'\nTwo components style one element with the same weight, so the file that loads last wins.\n'
	);
	for (const { outer, inner, properties } of undecided) {
		console.error(
			`  ${properties.join(', ')}\n    ${outer.file}  ${outer.selector}\n    ${inner.file}  ${inner.selector}`
		);
	}
	console.error(
		'\nDouble the class of the one that is to win, as in `.more.more :global(.btn)`.\n'
	);
	process.exit(1);
}

console.log(`style order: ${rules} styles, ${meetings.length} meet, and a weight decides each`);

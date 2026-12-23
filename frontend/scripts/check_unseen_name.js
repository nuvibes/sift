// `.unseen` hides, everywhere, and only `app.css` says how.
//
// A component with a rule of its own for that name adds to the hiding rule and never replaces it:
// what it meant to draw is one clipped pixel, still found by name and by every unit test. The rule
// is in `lib/unseen-name.js`. Not a ratchet: the count is zero and one is a failure.

import { readFile } from 'node:fs/promises';

import { everySvelteFile, fromSource, SOURCE } from './lib/tree.js';
import { unseenRulesIn } from './lib/unseen-name.js';

const files = await everySvelteFile(SOURCE);
const offenders = [];
for (const path of files) {
	for (const line of unseenRulesIn(await readFile(path, 'utf8'))) {
		offenders.push(`${fromSource(path)}:${line}`);
	}
}

/* A scan that found nothing would pass forever. */
if (files.length < 80) {
	console.error(
		`unseen-name: only ${files.length} components found under src/. Too few to be right.`
	);
	process.exit(1);
}

if (offenders.length > 0) {
	console.error(
		`\n  ${offenders.length} rule(s) for \`.unseen\` in a component:\n    ` +
			offenders.join('\n    ') +
			'\n  `app.css` hides everything that wears that name, so this is never drawn. Name the class\n' +
			'  for what it shows; to hide something from sight, wear `unseen` and write no rule for it.\n'
	);
	process.exit(1);
}

console.log(`unseen-name: ${files.length} components checked; only app.css dresses \`.unseen\`.`);

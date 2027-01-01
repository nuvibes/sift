import { readFile } from 'node:fs/promises';

import { datesWrittenIn } from './lib/time-format.js';
import { everyFile, fromSource, ratchet, SOURCE, withoutComments } from './lib/tree.js';

const THE_FORMATTER = 'lib/shell/when.ts';

const A_TEST = /\.(test|spec)\.ts$/;

let count = 0;
const offenders = [];

for (const path of await everyFile(SOURCE, ['.ts', '.svelte', '.js'])) {
	const where = fromSource(path);
	if (where === THE_FORMATTER || A_TEST.test(where) || where.endsWith('.d.ts')) continue;

	for (const { line, what } of datesWrittenIn(withoutComments(await readFile(path, 'utf8')))) {
		count += 1;
		offenders.push(`${where}:${line}  ${what}`);
	}
}

const complaint = await ratchet('one-time-format', 'written', count, {
	what: 'date(s) or time(s) written outside lib/shell/when.ts',
	instead:
		'Instead: import the moment\'s form from $lib/shell/when: `onRecord` for a record ("Today\n' +
		'    3:04:36 PM"), `sayWhen` with `exactly` on the hover for a live list, `dayOf` /\n' +
		'    `calendarDay` for a day, `timeOfDay` for a time under its day, `logTime` for a Log line.\n' +
		'    when.ts says which surface gets which.',
	offenders
});

if (complaint) {
	console.error(`\n  ${complaint}\n`);
	process.exit(1);
}

console.log(`One time format: ${count} date(s) still written outside lib/when.ts.`);

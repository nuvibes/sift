import { readFile, writeFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import {
	compareCoverage,
	describeMove,
	measure
} from '../../frontend/scripts/lib/coverage-ratchet.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const SUMMARY = join(HERE, '..', 'coverage', 'coverage-summary.json');
const BASELINE = join(HERE, 'desktop-coverage-baseline.json');
const ROOT = join(HERE, '..');

let summary;
try {
	summary = JSON.parse(await readFile(SUMMARY, 'utf8'));
} catch {
	console.error(
		`\ndesktop-coverage: no report at ${relative(ROOT, SUMMARY)}.\n` +
			`  Run it first (npm run test:coverage), which is what the gate script does.\n`
	);
	process.exit(1);
}

const files = Object.entries(summary).filter(([path]) => path !== 'total');

if (files.length < 5) {
	console.error(
		`\ndesktop-coverage: the report holds only ${files.length} files.\n` +
			`  That is too few to be right. Check that coverage.all is still true in vitest.config.ts:\n` +
			`  without it a file no test imports is ABSENT from the report rather than at zero.\n`
	);
	process.exit(1);
}

const untouched = files.filter(([, one]) => one.lines.pct === 0).map(([path]) => path);
const measured = measure(summary);

const baseline = JSON.parse(await readFile(BASELINE, 'utf8'));

if (
	baseline.untouched === undefined ||
	baseline.lines === undefined ||
	baseline.uncovered_lines === undefined
) {
	console.error(
		`\ndesktop-coverage: nothing recorded. Add "untouched": ${measured.untouched}, ` +
			`"lines": ${measured.lines}, "uncovered_lines": ${measured.uncovered_lines}.\n`
	);
	process.exit(1);
}

const verdict = compareCoverage(baseline, measured);
const complaints = [];

if (verdict.regressed.includes('untouched')) {
	complaints.push(
		`  ${measured.untouched} files are reached by no test, and the recorded number is ` +
			`${baseline.untouched}.\n` +
			`    A file with no test looks exactly like a file whose tests all pass. Write one, or\n` +
			`    (if it is wiring that only exists inside a running Electron) drive the real window\n` +
			`    instead and say so here.\n` +
			`    The new ones are among:\n` +
			untouched.map((one) => `      ${relative(ROOT, one)}`).join('\n')
	);
}

if (verdict.regressed.includes('lines')) {
	complaints.push(
		`  Line coverage is ${measured.lines}% (recorded ${baseline.lines}%) and ` +
			`${measured.uncovered_lines} lines run under no test (recorded ${baseline.uncovered_lines}).\n` +
			`    Both moved the wrong way together, which is code arriving with thinner tests than the\n` +
			`    rest of it. Test what was added.`
	);
}

if (complaints.length > 0) {
	console.error(
		`\nWhat the desktop shell's tests reach may only get better.\n\n${complaints.join('\n\n')}\n`
	);
	process.exit(1);
}

if (verdict.worse.length > 0 || verdict.better.length > 0) {
	if (process.env.SIFT_RECORD_COVERAGE === '1' || process.argv.includes('--record')) {
		const next = { ...baseline, ...measured };
		await writeFile(BASELINE, `${JSON.stringify(next, null, '\t')}\n`, 'utf8');
		console.log(
			`desktop-coverage: recorded ${measured.untouched} untouched / ${measured.lines}% lines / ` +
				`${measured.uncovered_lines} uncovered lines.`
		);
		process.exit(0);
	}
	console.error(
		`\ndesktop-coverage: moved from the recorded numbers. Record it in this commit.\n` +
			`${describeMove(baseline, measured, verdict)}\n` +
			`      SIFT_RECORD_COVERAGE=1 npm run gate:coverage\n` +
			`    or: node scripts/check_desktop_coverage.mjs --record\n`
	);
	process.exit(1);
}

console.log(
	`desktop-coverage: ${measured.untouched} files no test reaches, ${measured.lines}% of lines ` +
		`run, ${measured.uncovered_lines} uncovered (at the recorded numbers)`
);

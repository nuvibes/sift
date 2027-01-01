import { spawnSync } from 'node:child_process';

const FAILS_AT = ['high', 'critical'];

const ACCOUNTED_FOR = {};

const JUDGED_BELOW = {};

const run = spawnSync('npm audit --json', {
	shell: true,
	encoding: 'utf8',
	cwd: process.cwd()
});
if (!run.stdout) {
	console.error(`npm audit produced no output: ${run.error ?? run.stderr ?? 'no reason given'}`);
	process.exit(1);
}

const report = JSON.parse(run.stdout);
const found = Object.values(report.vulnerabilities ?? {});
const serious = found.filter((one) => FAILS_AT.includes(one.severity));

function idsBehind(row, seen = new Set()) {
	if (seen.has(row.name)) return [];
	seen.add(row.name);
	const ids = [];
	for (const via of row.via ?? []) {
		if (typeof via === 'object' && via.url) ids.push(String(via.url).split('/').pop());
		else if (typeof via === 'string' && report.vulnerabilities?.[via]) {
			ids.push(...idsBehind(report.vulnerabilities[via], seen));
		}
	}
	return [...new Set(ids)];
}

const unaccounted = [];
for (const one of serious) {
	const ids = idsBehind(one);
	const news = ids.filter((id) => !(id in ACCOUNTED_FOR));
	if (ids.length === 0 || news.length > 0) {
		unaccounted.push(`${one.name} (${one.severity}): ${news.join(', ') || 'no advisory id'}`);
	}
}

if (unaccounted.length > 0) {
	console.error('desktop: advisories this gate has never been told about:');
	for (const line of unaccounted) console.error(`  ${line}`);
	console.error(
		'\nFix it, or add the id to ACCOUNTED_FOR in desktop/scripts/check_audit.mjs with the\n' +
			'reason and what would retire it. An entry with no "until" is a dismissal.'
	);
	process.exit(1);
}

const below = found.filter(
	(one) => !serious.includes(one) && one.via?.some((via) => typeof via === 'object')
);
for (const one of below) {
	const judged = JUDGED_BELOW[one.name];
	const said = judged ? `${judged.reason} Until ${judged.until}` : 'not judged yet';
	console.log(`  ${one.name} (${one.severity}, ${idsBehind(one).join(', ')}): ${said}`);
}
for (const name of Object.keys(JUDGED_BELOW)) {
	if (!below.some((one) => one.name === name)) {
		console.log(`  ${name}: no longer reported, so its entry in JUDGED_BELOW can go`);
	}
}

const accounted = Object.keys(ACCOUNTED_FOR).length;
console.log(
	`desktop: ${found.length} advisories, ${serious.length} at ${FAILS_AT[0]} or above, ` +
		`all ${serious.length ? `accounted for (${accounted} written down)` : 'clear'}.`
);

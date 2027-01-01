import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const OUTPUT = join(here, '../../src/sift/web');

const REFERENCES = [
	/url\(\s*['"]?(https?:)?\/\/[^)'"]+/gi,
	/\bsrc\s*=\s*['"](https?:)?\/\/[^'"]+/gi,
	/\bhref\s*=\s*['"](https?:)?\/\/[^'"]+/gi,
	/@import\s+(url\()?\s*['"](https?:)?\/\/[^'")]+/gi
];

const OFFSITE_HOSTS = [
	'fonts.googleapis.com',
	'fonts.gstatic.com',
	'cdn.jsdelivr.net',
	'unpkg.com',
	'cdnjs.cloudflare.com',
	'ajax.googleapis.com',
	'use.typekit.net',
	'google-analytics.com',
	'googletagmanager.com'
];

async function* walk(dir) {
	let entries;
	try {
		entries = await readdir(dir, { withFileTypes: true });
	} catch {
		return;
	}
	for (const entry of entries) {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) yield* walk(path);
		else yield path;
	}
}

const READS = ['.html', '.css', '.js', '.json', '.webmanifest'];
const offences = [];
let checked = 0;

for await (const path of walk(OUTPUT)) {
	if (!READS.some((ext) => path.endsWith(ext))) continue;
	checked += 1;
	const text = await readFile(path, 'utf8');
	const where = relative(OUTPUT, path);

	for (const pattern of REFERENCES) {
		for (const match of text.matchAll(pattern)) {
			offences.push(`${where}  fetches  ${match[0].slice(0, 90)}`);
		}
	}

	for (const host of OFFSITE_HOSTS) {
		if (text.includes(host)) offences.push(`${where}  mentions  ${host}`);
	}
}

if (checked === 0) {
	console.error(
		`nothing to check in ${OUTPUT}.\n` +
			'This gate reads the built client, so it has to run after the build. Passing because there ' +
			'is nothing there would be the one result it must never give.'
	);
	process.exit(1);
}

if (offences.length > 0) {
	console.error('The built client reaches off this machine:\n');
	for (const offence of offences) console.error(`  ${offence}`);
	console.error(
		'\nEverything Sift serves is bundled and served from its own origin. Add the asset to the ' +
			'build instead of linking it.'
	);
	process.exit(1);
}

console.log(`ok   ${checked} built files, nothing fetched from off this machine`);

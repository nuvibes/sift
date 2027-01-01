import { existsSync, readFileSync } from 'node:fs';
import { readdir, readFile } from 'node:fs/promises';
import { join } from 'node:path';

import { reached } from './lib/imports.js';
import {
	fromSource,
	ratchet,
	SOURCE,
	everySvelteFile as svelteFiles,
	withoutComments
} from './lib/tree.js';

const PRIMITIVES = 'lib/components/common';
const SHARED = 'lib';
const GALLERY = 'routes/design/+page.svelte';

const EXEMPTION = 'WHY NOT BITS-UI:';

const DRAWS_NOTHING = 'NOT ON THE GALLERY:';

const NOT_A_COMPONENT = /\.(ts|js)$/;

const SCREENS = [
	'lib/settings-ui/',
	'lib/library/',
	'lib/jobs/',
	'lib/components/theater/',
	'lib/components/insights/',
	'lib/components/player/',
	'lib/components/organize/',
	'lib/components/downloads/',
	'lib/components/faces/',
	'lib/components/suggestions/',
	'lib/components/AssetGrid.svelte',
	'lib/components/AssetModal.svelte',
	'lib/components/AssetView.svelte'
];

const HARNESSES = /(Harness|Probe)\.svelte$/;

const everySvelteFile = [];

async function listShared() {
	const found = [];
	const walk = async (dir) => {
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const full = join(dir, entry.name);
			if (entry.isDirectory()) {
				await walk(full);
				continue;
			}
			if (!entry.name.endsWith('.svelte')) continue;
			if (entry.name.endsWith('.test.svelte')) continue;
			if (HARNESSES.test(entry.name)) continue;
			if (NOT_A_COMPONENT.test(entry.name)) continue;
			const where = full.slice(SOURCE.length + 1).replaceAll('\\', '/');
			everySvelteFile.push(where);
			if (SCREENS.some((prefix) => where.startsWith(prefix))) continue;
			found.push(where);
		}
	};
	await walk(join(SOURCE, SHARED));
	return found.sort();
}

const reachableFromGallery = () =>
	reached(GALLERY, (path) => readFileSync(join(SOURCE, path), 'utf8'));

const primitives = await listShared();
const galleryHere = existsSync(join(SOURCE, GALLERY));
const reachable = galleryHere ? reachableFromGallery() : null;

if (primitives.length < 20) {
	console.error(
		`\nbits-first: found only ${primitives.length} shared components in src/${PRIMITIVES}.\n` +
			`  That is too few to be right: the folder has moved, or this gate is reading the wrong one.\n`
	);
	process.exit(1);
}

const unexplained = [];
const missingFromGallery = [];

for (const where of primitives) {
	const path = join(SOURCE, where);
	const source = await readFile(path, 'utf8');

	if (where.startsWith(`${PRIMITIVES}/`)) {
		const usesLibrary = /from\s+'bits-ui'/.test(source);
		if (!usesLibrary && !source.includes(EXEMPTION)) unexplained.push(where);
	}

	if (reachable && !reachable.has(where) && !source.includes(DRAWS_NOTHING))
		missingFromGallery.push(where);
}

const complaints = [];

if (unexplained.length > 0) {
	complaints.push(
		`${unexplained.length} shared component(s) neither use bits-ui nor say why not.\n` +
			`    Add ONE line near the top of the component's comment, in this exact spelling:\n` +
			`      ${EXEMPTION} <the reason>\n` +
			`    A real reason is "bits-ui has no such primitive: this is shape and colour only" or\n` +
			`    "the site element already does all of it". "It was quicker" is not one; if the\n` +
			`    library has the behaviour, use the library.\n` +
			`    Which ones:\n${unexplained.map((one) => `      ${one}`).join('\n')}`
	);
}

const now = missingFromGallery.length;

if (galleryHere) {
	const absent = await ratchet('bits-first', 'absentFromGallery', now, {
		what: 'shared component(s) not reachable from the gallery',
		instead:
			`Draw it on src/${GALLERY}, in the section it belongs to, using the REAL component.\n` +
			`    A gallery that redraws its own version of a thing is one more implementation of it.\n` +
			`    If it genuinely draws nothing (a host that only hands things to a snippet, or a\n` +
			`    singleton the layout already renders), say so in the file, in this exact spelling:\n` +
			`      ${DRAWS_NOTHING} <the reason>`,
		offenders: missingFromGallery
	});
	if (absent) complaints.push(absent);
}

const namingNothing = SCREENS.filter(
	(prefix) => !everySvelteFile.some((where) => where.startsWith(prefix))
);
if (namingNothing.length > 0) {
	complaints.push(
		`these screens are excused and there is nothing there to excuse:\n` +
			namingNothing.map((one) => `      ${one}`).join('\n') +
			`\n    A prefix that matches no file was renamed or deleted. Take it out.`
	);
}

const aimless = [];
for (const path of await svelteFiles(SOURCE)) {
	const code = withoutComments(await readFile(path, 'utf8'));
	for (const portal of code.matchAll(/<(?:[\w.]+\.)?Portal\b(?![^>]*\bto=)[^>]*>/g)) {
		const line = code.slice(0, portal.index).split('\n').length;
		aimless.push(`${fromSource(path)}:${line}  ${portal[0]}`);
	}
}
if (aimless.length > 0) {
	complaints.push(
		`${aimless.length} portal(s) with no \`to\`, so what they hold is drawn at the end of the page.\n` +
			`    Nothing there is seen while a part of the page fills the whole screen. Write\n` +
			`      to={stage.whatFillsTheWindow ?? undefined}\n` +
			`    with \`stage\` from '$lib/components/shell/stage.svelte', or pass on a \`portalTo\`.\n` +
			`    Which ones:\n${aimless.map((one) => `      ${one}`).join('\n')}`
	);
}

if (complaints.length > 0) {
	console.error('\nbits-ui first, or say why not, and draw it either way.\n');
	for (const complaint of complaints) console.error(`  ${complaint}\n`);
	process.exit(1);
}

console.log(
	`bits-first: ${primitives.length} shared components, all accounted for; ` +
		(galleryHere
			? `${now} not yet on the gallery (at the recorded number)`
			: 'the gallery is not in this tree, so its half was not measured')
);

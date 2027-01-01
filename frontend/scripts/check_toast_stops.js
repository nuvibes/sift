#!/usr/bin/env node
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import {
	clientToasts,
	messagesOf,
	namesAsWords,
	punctuation,
	serverToasts,
	wouldBeCorrected
} from './lib/toast-words.js';
import { FRONTEND, SOURCE, everyFile, fromSource } from './lib/tree.js';

const KNOWN = [
	['Link copied.', 'a full stop on one sentence'],
	['Tagged ${count} files.', 'a full stop on one sentence'],
	['Exact matches are filled in; the rest waits', 'a semicolon'],
	['That was saved, it is in Activity', 'a comma splicing two sentences'],
	["${n} deleted, ${m} couldn't be", 'a comma splicing two sentences'],
	['Saved as "x" , in the panel', 'a stray space']
];
for (const [bad, rule] of KNOWN) {
	if (!punctuation(bad).includes(rule)) {
		console.error(`The toast reader no longer finds ${rule} in: ${bad}`);
		process.exit(1);
	}
}
for (const fine of [
	'Link copied',
	'Downloading...',
	'Downloaded. The file is in your downloads folder, ready to drag anywhere.',
	'Is that the right file?',
	'Kept local, so not offered',
	''
]) {
	if (punctuation(fine).length > 0 || wouldBeCorrected(fine)) {
		console.error(`The toast reader fires on a message that is already right: ${fine}`);
		process.exit(1);
	}
}
if (
	namesAsWords('Already in ${collection?.name ?? "that"}').length !== 1 ||
	messagesOf("a ? 'One.' : `${n} more.`").length !== 2 ||
	messagesOf("['Added to ', thing('tag', id, name), '.']")[0] !== 'Added to ${}.'
) {
	console.error('The toast reader no longer reads a name, a ternary or a list of pieces.');
	process.exit(1);
}

const PLAIN = {
	'lib/entity/delete-from-page.ts': ['name'],
	'lib/components/entity/wall-verbs.svelte.ts': [],
	'lib/components/common/PickDialog.svelte': ['name'],
	'lib/components/common/PickMenu.svelte': ['name'],
	'lib/components/shell/SavedFilters.svelte': ['kept.name'],
	'lib/settings-ui/Users.svelte': ['user.username'],
	'lib/capture/capture.svelte.ts': ['name'],
	'lib/library/FolderExplorer.svelte': ['folder.name'],
	'lib/library/library.svelte.ts': ['root.name'],
	'lib/player/snapshot.ts': ['name'],
	'lib/components/suggestions/FolderSuggestions.svelte': ['named(row)'],
	'lib/components/organize/FileMatches.svelte': ['one.box_name']
};

const complaints = [];
let read = 0;

for (const full of await everyFile(SOURCE, ['.svelte', '.ts'])) {
	const where = fromSource(full);
	if (where.includes('.test.') || where.startsWith('routes/design/')) continue;
	const text = await readFile(full, 'utf8');
	if (!text.includes('toasts.') && !text.includes('decided(')) continue;
	for (const { line, messages } of clientToasts(text)) {
		for (const message of messages) {
			read += 1;
			for (const rule of punctuation(message))
				complaints.push(`src/${where}:${line}  ${rule}: ${message}`);
			for (const name of namesAsWords(message)) {
				if ((PLAIN[where] ?? []).includes(name)) continue;
				complaints.push(
					`src/${where}:${line}  a name said as words (\${${name}}): make it a piece`
				);
			}
		}
	}
}

const SLICES = join(FRONTEND, '..', 'src', 'sift', 'slices');
let server = 0;
for (const full of (await everyFile(SLICES, ['.py'])).filter((one) =>
	/(^|[\\/])[a-z_]*router[a-z_]*\.py$/.test(one)
)) {
	const where = full.slice(SLICES.length + 1).replaceAll('\\', '/');
	for (const { line, message, pieces } of serverToasts(await readFile(full, 'utf8'))) {
		server += 1;
		for (const rule of punctuation(message, { stops: false }))
			complaints.push(`src/sift/slices/${where}:${line}  ${rule}: ${message}`);
		if (!pieces && namesAsWords(message).length > 0)
			complaints.push(
				`src/sift/slices/${where}:${line}  a name said as words with no pieces beside it: ${message}`
			);
	}
}

if (complaints.length > 0) {
	console.error(
		"These toasts read wrong, or say a thing's name as words where its piece would carry its id:\n"
	);
	for (const one of complaints) console.error('  ' + one);
	console.error(
		'\nOne sentence takes no full stop; two sentences, not a semicolon or a comma, carry two ideas.\n' +
			'A thing a toast names is a piece (`thing(kind, id, name)` in `toast-pieces.ts`), or on the\n' +
			'server a `pieces=` line beside `said`; a name with no page goes in PLAIN with its reason.'
	);
	process.exit(1);
}

if (read < 300 || server < 5) {
	console.error(
		`Only ${read} client toasts and ${server} server sentences were read; the reader has stopped matching.`
	);
	process.exit(1);
}

console.log(
	`every toast reads right and names its things as pieces (${read} client, ${server} server)`
);

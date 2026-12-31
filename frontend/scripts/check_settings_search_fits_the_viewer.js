// A guest searching Settings is offered only what a guest is drawn.
//
// On every pane a guest can open (`sections.ts`), an entry in `SEARCHABLE` whose row or heading the
// pane draws only inside an admin condition says `admin: true`, and one a guest is drawn does not.
// The conditions are read from the parsed markup, through every settings component the pane is made
// of (see `lib/settings-search-viewer.js`). A condition that cannot be read as "an admin" counts as
// drawn for everybody.
//
// An entry the markup does not answer for (its name is handed over in an object, or its condition
// is an answer that arrives while the screen runs) is named in SAID_HERE with who is drawn it and
// why, and is held to that. One left unnamed is refused, and so is a line that is not needed.
//
// Run: node scripts/check_settings_search_fits_the_viewer.js

import { readFileSync } from 'node:fs';
import { readdir } from 'node:fs/promises';
import { join } from 'node:path';

import { loadSearchModule } from './lib/settings-search-covers.js';
import { drawnFor, everythingDrawnBy, panesOf } from './lib/settings-search-viewer.js';
import { fromSource, SOURCE } from './lib/tree.js';

/** @typedef {import('./lib/settings-search-viewer.js').Drawing} Drawing */
/** @typedef {import('./lib/settings-search-viewer.js').Entry} Entry */

const PANES = join(SOURCE, 'lib', 'settings-ui');

/** How many must be read before an answer is believed: a moved folder reads as zero. */
const AT_LEAST = { panes: 5, judged: 30 };

/** Keyed `section: name`. @type {Record<string, { admin: boolean, why: string }>} */
const SAID_HERE = {
	'documentation: Documentation': { admin: false, why: 'the pane itself' },
	'general: The computer running Sift': {
		admin: true,
		why: 'the server names that computer to an admin only'
	},
	'general: This window': { admin: false, why: 'a heading that holds the name of the computer' },
	'general: New library location': { admin: true, why: 'a row of Libraries, named in an object' },
	'get-to-know: Learning paths': { admin: false, why: 'the pane itself' },
	'playback: Transcoded videos': {
		admin: true,
		why: 'a block whose settings are all for the whole install, sent to an admin only'
	},
	'playback: Where you left off': { admin: false, why: "a block of each person's own settings" },
	'privacy: Network sharing': { admin: false, why: 'a heading drawn for anybody but an admin' }
};

const read = (/** @type {string} */ file) => readFileSync(join(PANES, file), 'utf8');
const loaded = new Map();
const load = (/** @type {string} */ module) =>
	loadSearchModule(module, (name) => read(`${name}.ts`), loaded);

const { SETTINGS_SECTIONS, resolveAddress } = /** @type {any} */ (load('sections'));
const panes = panesOf(read('SettingsPane.svelte'));
/** @type {string[]} */
const offenders = [];

/** @type {Map<string, Drawing[]>} */
const drawn = new Map();
for (const { id, admin } of SETTINGS_SECTIONS) {
	if (admin) continue;
	const file = panes.get(id);
	if (file) drawn.set(id, everythingDrawnBy(file, read, load));
	else offenders.push(`${id}: no pane in SettingsPane.svelte is drawn for this section`);
}

/** @type {Entry[]} */
const entries = (await readdir(PANES))
	.filter((name) => name.endsWith('.search.ts'))
	.flatMap((name) => /** @type {Entry[]} */ (load(name.replace(/\.ts$/, '')).SEARCHABLE ?? []));

const unused = new Set(Object.keys(SAID_HERE));
let judged = 0;
for (const entry of entries) {
	const { section, key } = resolveAddress(entry.section, entry.key, entry.show);
	const drawings = drawn.get(section);
	if (!drawings) continue;
	const found = drawnFor({ name: entry.name, key }, drawings);
	const marked = entry.admin === true;
	const here = `${section}: ${entry.name}`;
	const told = SAID_HERE[here];
	if (told && told.admin !== found?.admin) {
		unused.delete(here);
		if (told.admin !== marked) {
			offenders.push(`"${here}" must ${told.admin ? '' : 'not '}say \`admin: true\`: ${told.why}`);
		}
		continue;
	}
	if (!found) {
		offenders.push(`"${here}" is drawn by no name or key read here: say who sees it in SAID_HERE`);
		continue;
	}
	judged++;
	if (found.admin === marked) continue;
	const where = `${fromSource(join(PANES, found.at.file))}:${found.at.line}`;
	offenders.push(
		found.admin
			? `"${entry.name}" is drawn for an admin only (${where}) and needs \`admin: true\``
			: `"${entry.name}" says \`admin: true\` and is drawn for a guest (${where})`
	);
}
for (const one of unused) offenders.push(`SAID_HERE names "${one}", which needs no line there`);

if (drawn.size < AT_LEAST.panes || judged < AT_LEAST.judged) {
	offenders.push(`read ${drawn.size} panes and ${judged} entries, too few to be right`);
}
if (offenders.length > 0) {
	console.error(
		`\n  settings-search-viewer: ${offenders.length} problem(s) with who an entry is offered to:\n` +
			`    ${offenders.join('\n    ')}\n\n` +
			"  `admin: true` on an entry of a pane's `SEARCHABLE` leaves it out of a guest's search.\n"
	);
	process.exit(1);
}

console.log(
	`Settings search: ${judged} entries on the ${drawn.size} panes a guest can open are offered to ` +
		'whoever is drawn them.'
);

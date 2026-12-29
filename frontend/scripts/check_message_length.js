// A confirm, a dialog's lead, an empty state and a notice say what happens and what is lost in two
// sentences at most, each of 25 words at most; anything more goes under "More about this".
//
// The limits are `message_shape` in `tests/gates/data/vocabulary.json`. Each message is read the
// way the screen joins it (`lib/messages.js`); its longest reading is judged. A message the source
// cannot join (a sentence handed in whole at run time) is named in `ASSEMBLED` with the reason, so
// it is never passed in silence. Not a ratchet: one is a failure.
//
//     node scripts/check_message_length.js           the gate
//     node scripts/check_message_length.js --list    every message, longest first, as a table

import { readFile } from 'node:fs/promises';

import { messagesIn, verdict } from './lib/messages.js';
import { everySvelteFile, fromSource, SOURCE } from './lib/tree.js';
import { loadVocabulary } from './lib/vocabulary.js';

/**
 * Messages the source cannot join, by `file  where` (`where` as the gate prints it), each with why
 * it passes unread.
 *
 * @type {Record<string, string>}
 */
export const ASSEMBLED = {
	'lib/components/AssetGrid.svelte  Empty children':
		"the wall's empty sentence, handed in by each wall",
	'lib/components/shell/FacetPanel.svelte  Note children':
		"the wall's empty sentence, handed in by the bar",
	'lib/components/FileRecordPanel.svelte  Note children':
		'why the frames could not be read, a sentence the server writes',
	'lib/components/FacesInThis.svelte  Note children':
		"why no look for faces is coming, the read's own sentence from the server",
	'lib/components/common/ConfirmDialog.svelte  Modal description={says ? consequence : undefined}':
		"the confirm's consequence, judged where each ConfirmDialog is written",
	'lib/components/common/HistoryList.svelte  Empty children':
		"the list's empty sentence, handed in by its caller",
	'lib/components/organize/NotDeletedList.svelte  Problem message="{counted(files.length)} {noun} couldn\'t be deleted.{because}"':
		'the reason is one sentence handed in by each panel, or nothing',
	'lib/components/common/PickDialog.svelte  Modal description={subject}':
		'the name of what is being picked for, handed in by the caller',
	'lib/components/common/Notice.svelte  ShellBanner children':
		"the notice's one or two sentences, handed in by what offers it",
	'lib/components/entity/EntityGrid.svelte  Empty children':
		"the wall's empty sentence, handed in by each wall",
	'lib/components/entity/EntityHistory.svelte  Empty children':
		"the entity's own words, handed in by its page",
	'lib/components/entity/EntityWallFlows.svelte  ConfirmDialog consequence={verbs.deleteConsequence}':
		"each wall's delete facts, a class getter over the wall's own table",
	'lib/components/entity/RenameDialog.svelte  ConfirmDialog {consequence}':
		'the rename consequence, handed in by its caller',
	'lib/components/swap/AskForSwap.svelte  ConfirmDialog consequence={swapAsk.consequence}':
		"the request's question by what was asked for, a class getter over the request's own words",
	"lib/components/HiddenDialog.svelte  Modal description={target?.label ?? ''}":
		'the name of the thing being hidden',
	'lib/components/organize/IdentifiedForPerson.svelte  Empty children':
		"the tab's blurb, picked from the tab table at run time",
	'lib/components/ShareDialog.svelte  Modal description={subject}':
		'the name of the thing being shared',
	'lib/components/shell/AskAgain.svelte  Modal description={askAgain.why ?? ASK_AGAIN.why}':
		"why the server asks again, the server's one sentence",
	'lib/components/shell/DamagedLibraryBanner.svelte  ShellBanner children':
		"one sentence, then the server's refusal (held by tests/gates/test_refusals_are_two_sentences.py) or one asking for an admin",
	'lib/components/shell/SearchRefused.svelte  Empty children':
		"the server's one sentence for a search with too many filters, held by src/sift/slices/search/tests/test_most_filters.py",
	'lib/components/shell/SigningReminder.svelte  ShellBanner children':
		'one sentence per change, from a function over the change',
	'lib/components/swap/SwapProgress.svelte  Empty children':
		"each way's waiting line, from the each block's own table",
	'lib/library/ChangeLocation.svelte  Note children':
		"one sentence naming the folders, `COPY.last` in the pane's words",
	'lib/settings-ui/Documentation.svelte  Note children':
		'a note from the documentation pages, written in docs/',
	'lib/settings-ui/FacesLists.svelte  Empty children':
		"why the list is unavailable, the server's one sentence",
	'lib/settings-ui/Ledger.svelte  Note children':
		'a failure line, set from the server or the copy module',
	'lib/settings-ui/Maintenance.svelte  ConfirmDialog consequence={tidyConsequence}':
		"each tidying's `lost`, one sentence, held by src/sift/kernel/tests/test_tidy.py",
	'lib/settings-ui/Recorder.svelte  Note children':
		"a recording's notes and what would settle it, the server's sentences, held by src/sift/slices/diagnosis/tests",
	'lib/settings-ui/RecognitionNote.svelte  Note children':
		'the recognition status, handed in by its caller',
	'lib/settings-ui/ServerFirewall.svelte  Note children':
		'a failure line, set from the copy module',
	'routes/insights/recaps/[id]/+page.svelte  Note children':
		"the recap's hidden line, the server's one sentence",
	'lib/jobs/JobsScreen.svelte  Note children':
		'the count of the work behind the tabs, from a function over the queue',
	'routes/swap/+page.svelte  Empty children':
		"the swap's waiting line, from a function over the session"
};

/** A test harness mounts a component to drive it; that is a test using it, not a screen. */
const A_HARNESS = /\.test\.svelte$/;

const limits = /** @type {any} */ (loadVocabulary()).message_shape;
const listing = process.argv.includes('--list');
const offenders = [];
const unread = [];
const rows = [];
const allowed = new Set();
/** @type {Set<string>} */
const handedIn = new Set();
let handedInCount = 0;

for (const path of await everySvelteFile(SOURCE)) {
	const file = fromSource(path);
	if (A_HARNESS.test(file)) continue;
	for (const message of messagesIn(await readFile(path, 'utf8'), path)) {
		const key = `${file}  ${message.where}`;
		const { is, said } = verdict(message, key, ASSEMBLED, limits);
		rows.push({ file, message, said });
		if (is === 'handed-in') {
			handedIn.add(/** @type {string} */ (message.handedIn));
			handedInCount += 1;
		} else if (is === 'allowed') allowed.add(key);
		else if (is === 'unread') unread.push(`${file}:${message.line}  ${message.where}`);
		else if (is === 'over' && said) {
			offenders.push(
				`${file}:${message.line}  ${message.kind}, ${said.sentences} sentences, longest ${said.longest} words\n        ${said.text}`
			);
		}
	}
}

if (listing) {
	rows.sort(
		(a, b) =>
			(b.said?.sentences ?? 0) - (a.said?.sentences ?? 0) ||
			(b.said?.text.length ?? 0) - (a.said?.text.length ?? 0)
	);
	console.log('file\tline\tkind\ttitle\tsentences\twords\ttext');
	for (const { file, message, said } of rows) {
		const words = said ? said.text.split(/\s+/).filter(Boolean).length : 0;
		console.log(
			[
				file,
				message.line,
				message.kind,
				message.where,
				said?.sentences ?? '?',
				words,
				said?.text ?? '(assembled at run time)'
			].join('\t')
		);
	}
	process.exit(0);
}

const stale = Object.keys(ASSEMBLED).filter((key) => !allowed.has(key));
const fails = [];
if (offenders.length > 0) {
	fails.push(
		`${offenders.length} message(s) over ${limits.sentences} sentences or ${limits.sentence_words} words a sentence:\n    ` +
			offenders.join('\n    ') +
			'\n  Instead: what happens and what is lost; the rest under "More about this" (`MoreAbout`).'
	);
}
if (unread.length > 0) {
	fails.push(
		`${unread.length} message(s) with a sentence the source cannot show:\n    ` +
			unread.join('\n    ') +
			'\n  Instead: write the words where the gate can read them, or name the message in ASSEMBLED with why.'
	);
}
if (stale.length > 0) {
	fails.push(
		`${stale.length} ASSEMBLED entr(ies) that name no message:\n    ${stale.join('\n    ')}`
	);
}
if (fails.length > 0) {
	console.error(`\n  ${fails.join('\n\n  ')}\n`);
	process.exit(1);
}

console.log(
	`Message length: ${rows.length} messages within ${limits.sentences} sentences; ${allowed.size} assembled at run time, each named: ${[...allowed].join('; ')}; ${handedInCount} failure lines say only what is handed in at run time, held by ${[...handedIn].join(', ')}.`
);

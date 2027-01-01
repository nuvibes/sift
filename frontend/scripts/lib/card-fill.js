/** @type {Record<string, { flat: string[], why: string }>}
 */
export const CARDS = {
	'lib/components/common/Panel.svelte': {
		flat: ['.raised'],
		why: 'a raised panel standing on the page; `.raised` alone is the floating form'
	},
	'lib/components/common/ChoiceCard.svelte': { flat: [], why: 'a Settings choice' },
	'lib/components/entity/EntityCard.svelte': { flat: [], why: 'a card on the People wall' },
	'lib/components/FacesInThis.svelte': { flat: [], why: "a face's card on a file" },
	'lib/components/insights/RecapCard.svelte': { flat: [], why: 'a recap card kept hidden' },
	'lib/library/AddFolder.svelte': { flat: [], why: 'the add-a-folder card' },
	'routes/downloads/DownloadDetail.svelte': { flat: [], why: "a download's detail card" },
	'lib/settings-ui/ThemeChoices.svelte': {
		flat: ['.accents :global(.accent)'],
		why: "a base's miniature card; the accent pills are chips"
	}
};

/** @type {Record<string, string>}
 */
export const EXCUSED = {
	'lib/components/SettingsModal.svelte': 'the close button of a dialog',
	'lib/components/Tile.svelte': 'the ground under a picture, seen only until the picture arrives',
	'lib/components/common/ActionBar.svelte': 'a floating bar',
	'lib/components/common/Drawer.svelte': 'a sheet',
	'lib/components/common/Empty.svelte': 'the disc behind an empty screen glyph',
	'lib/components/common/FormCard.svelte': 'a form has no ground at rest; this is its drop state',
	'lib/components/common/HistoryRow.svelte': "a history row's mark",
	'lib/components/common/PictureViewer.svelte': 'a button over a picture',
	'lib/components/common/PinBox.svelte': 'a field under the pointer',
	'lib/components/common/ShellBanner.svelte': "the shell's own banner row",
	'lib/components/common/Skeleton.svelte': 'a placeholder while a screen loads',
	'lib/components/common/Toaster.svelte': 'a floating toast',
	'lib/components/insights/cards/Wall.svelte':
		"a Saved Layout's cells in miniature, each a thumbnail's frame",
	'lib/components/common/Tooltip.svelte': 'a floating tooltip',
	'lib/components/faces/MoveFacesDialog.svelte': 'the ground under a face picture in a dialog',
	'lib/components/faces/PileDetail.svelte': 'the ground under a face picture',
	'lib/components/organize/IdentifiedForPerson.svelte': 'the ground under a face picture',
	'lib/components/organize/MatchRow.svelte': 'a row',
	'lib/components/organize/TaggerPanel.svelte': 'a bar held at the foot of the panel',
	'lib/components/shell/FacetPanel.svelte':
		"the panel's own line about its filters, kept in sight while the panel scrolls under it",
	'lib/components/shell/FilterBar.svelte': 'the bar and its floating editor',
	'lib/components/common/TipCard.svelte': 'a popover: a Notice or a tour step over the page',
	'lib/components/theater/CellControls.svelte': "a bar's floating panel",
	'lib/library/FolderPicker.svelte': 'a chooser inside a sheet',
	'lib/settings-ui/ApplicationLog.svelte': 'a well holding the log, and its pinned day',
	'lib/settings-ui/RecognitionNote.svelte': "a note's ground inside a settings row",
	'lib/settings-ui/SettingsShell.svelte': "the chosen section in a dialog's list",
	'lib/settings-ui/Tunnels.svelte': 'a drop zone',
	'routes/library-location/+page.svelte': 'a well holding a folder path'
};

const GALLERY = /^routes\/design\//;

const FLAT = /\bbackground(?:-color)?\s*:\s*var\(\s*--sift-surface-2\s*\)/;

const LIT = /var\(\s*--sift-card(?:-fill)?\s*\)/;

/** @param {string} code
 * @returns {{ selector: string, body: string, line: number }[]}
 */
function rules(code) {
	/** @type {{ selector: string, body: string, line: number }[]} */
	const found = [];
	for (const match of code.matchAll(/([^{};]+)\{([^{}]*)\}/g)) {
		const line = code.slice(0, (match.index ?? 0) + match[0].indexOf('{')).split('\n').length;
		found.push({
			selector: (match[1].trim().split('\n').pop() ?? '').trim(),
			body: match[2],
			line
		});
	}
	return found;
}

/** @param {string} code the file with its comments taken out
 * @param {string} where the file's path from `src`
 * @returns {{ line: number, what: string }[]}
 */
export function unlitCardsIn(code, where) {
	if (GALLERY.test(where)) return [];
	const flat = rules(code).filter((rule) => FLAT.test(rule.body));
	const card = CARDS[where];

	if (card) {
		const refused = flat
			.filter((rule) => !card.flat.includes(rule.selector))
			.map((rule) => ({
				line: rule.line,
				what: `a card painted in the flat card tone (\`${rule.selector}\`): ${card.why}`
			}));
		if (!LIT.test(code)) {
			refused.push({ line: 1, what: `a card that never wears the card's ground: ${card.why}` });
		}
		return refused;
	}

	if (where in EXCUSED) {
		if (flat.length > 0) return [];
		return [{ line: 1, what: 'excused, and paints no flat card tone: take it off the list' }];
	}
	return flat.map((rule) => ({
		line: rule.line,
		what:
			`the flat card tone in a file nobody has named (\`${rule.selector}\`): a card wears ` +
			'`--sift-card`; anything else is excused in `scripts/lib/card-fill.js` with its reason'
	}));
}

/** @param {string} code the layout with its comments taken out
 * @returns {string[]}
 */
export function unlitScreenIn(code) {
	const all = rules(code);
	const screen = all.find((one) => one.selector === '.content');
	if (!screen) return ['no `.content` rule: the shell paints no screen'];
	const faults = [];
	if (!/\bbackground\s*:\s*var\(\s*--sift-page-fill\s*\)/.test(screen.body)) {
		faults.push("the shell's screen is not painted with `--sift-page-fill`");
	}
	const onCover = all.find((one) => /^\.content:has\(.*\.frame\.on-a-picture/.test(one.selector));
	if (!onCover || !/\bbackground\s*:\s*var\(\s*--sift-bg\s*\)/.test(onCover.body)) {
		faults.push("the screen under an entity's blurred cover is not the flat canvas");
	}
	return faults;
}

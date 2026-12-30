// What `check_press_height.js` refuses, as a function of one file's code (comments already taken
// out) and where the file is, so the unit suite can hand it lines and watch it refuse them.
//
// Every press is one height, `--control-height`, whatever its tone. The small height is a press
// inside something that is itself small, and a press cannot ask for it: a holder in `KEPT` gives it
// to what it draws (`PressSize size="small"`, or `givePressSize('small')`), and `Button` reads it.
// So the refusals are the ways around that:
//
//   - a `size` handed to a press;
//   - the small height given, or the small token read, by a file that is not a kept holder;
//   - a settings row whose press is filled or a link, where only a typed form's Save is filled.

/** The holders whose presses are small, as paths from `src`, each with what it is. */
export const KEPT = {
	'lib/components/common/Notice.svelte': 'a Notice',
	'lib/tips/HintPress.svelte': 'the press a Hint hangs from',
	'lib/components/common/Toaster.svelte': 'a toast',
	'lib/jobs/GridRow.svelte': "a row of the tasks' table",
	'routes/downloads/DownloadRow.svelte': 'a row of Downloads',
	'lib/components/player/MiniPlayer.svelte': "the mini player's bar",
	'lib/components/FacesInThis.svelte': "a face card's own presses"
};

/** The primitives that draw a press at the height they are given, and the token's home. */
const DRAWS_THE_SIZE = [
	'app.css',
	'lib/components/common/Button.svelte',
	'lib/components/common/MenuButton.svelte'
];

/** A rule dressing a press (a `button`, a `.btn`) at a small height written as a number. */
const LITERAL = /(^|\n)([^{}\n]*(?:\bbutton\b|\.btn\b)[^{}\n]*)\{([^}]*)\}/g;
const SMALL_NUMBER = /(?:^|[;\s])(?:min-)?(?:block-size|height)\s*:\s*(?:3[0-4]px|2rem)\b/;

/** A press's opening tag; an arrow function inside an attribute does not end it. */
const PRESS = /<(Button|SplitButton|ChooseFile|MenuButton)\b((?:=>|[^>])*?)\/?>/g;

/** The holders on a settings pane whose press is the row's act. */
const ROW = /<(\/?)(LabelledRow|FieldRow|ActionRow|SettingRow|FormCard)\b/g;

/** A snippet a pane hands to a row as its act, its press or its control. */
const ACT = /\{#snippet\s+(?:act|actions|press|beside|control|trailing)\w*\s*\(/g;

/** @param {string} text @param {number} index */
function lineOf(text, index) {
	return text.slice(0, index).split('\n').length;
}

/** @param {string} where */
const isPane = (where) => where.startsWith('lib/settings-ui/') && where.endsWith('.svelte');

/**
 * Each settings row's body, from its opening tag to its closing one, with any dialog inside it
 * blanked: a dialog's presses are the dialog's, not the row's.
 *
 * @param {string} code
 * @returns {{ start: number, body: string }[]}
 */
function rowsIn(code) {
	const found = [];
	const stack = [];
	for (const match of code.matchAll(ROW)) {
		if (match[1] === '') {
			const end = code.indexOf('>', match.index);
			if (code[end - 1] === '/') continue;
			stack.push(match.index);
		} else {
			const start = stack.pop();
			if (start === undefined) continue;
			const body = code
				.slice(start, match.index)
				.replace(/<Modal\b[\s\S]*?<\/Modal>/g, (dialog) => dialog.replace(/[^\n]/g, ' '));
			found.push({ start, body });
		}
	}
	for (const act of code.matchAll(ACT)) {
		const end = code.indexOf('{/snippet}', act.index);
		if (end > -1) found.push({ start: act.index, body: code.slice(act.index, end) });
	}
	return found;
}

/**
 * Every way around the one press height in one file.
 *
 * @param {string} code the file with its comments taken out
 * @param {string} where its path from `src`
 * @returns {{ line: number, what: string }[]}
 */
export function pressHeightFaultsIn(code, where) {
	const found = [];
	const kept = where in KEPT;

	for (const press of code.matchAll(PRESS)) {
		if (/\ssize\s*=/.test(press[2])) {
			found.push({
				line: lineOf(code, press.index),
				what: `a size handed to ${press[1]}: a press takes the height its holder gives`
			});
		}
	}

	if (!kept) {
		for (const given of code.matchAll(
			/<PressSize\b[^>]*\ssize\s*=[^>]*small|givePressSize\([^;]*['"]small['"]/g
		)) {
			found.push({
				line: lineOf(code, given.index),
				what: 'the small height given by a holder that is not kept small'
			});
		}
		if (!DRAWS_THE_SIZE.includes(where)) {
			for (const token of code.matchAll(/--control-height-sm\b/g)) {
				found.push({
					line: lineOf(code, token.index),
					what: 'the small height (`--control-height-sm`) outside a kept holder'
				});
			}
			for (const rule of code.matchAll(LITERAL)) {
				if (!SMALL_NUMBER.test(rule[3])) continue;
				found.push({
					line: lineOf(code, rule.index + rule[1].length),
					what: 'a press dressed at a small height written as a number'
				});
			}
		}
	}

	if (isPane(where)) {
		const seen = new Set();
		for (const row of rowsIn(code)) {
			for (const press of row.body.matchAll(PRESS)) {
				const attributes = press[2];
				const loud = /\stone\s*=\s*(?:"(?:primary|link)"|\{[^}]*'(?:primary|link)')/.exec(
					attributes
				);
				if (!loud) continue;
				const save =
					/\stype="submit"/.test(attributes) && /\sicon=(?:"save"|\{[^}]*'save')/.test(attributes);
				if (/primary/.test(loud[0]) && save) continue;
				const line = lineOf(code, row.start + press.index);
				if (seen.has(line)) continue;
				seen.add(line);
				found.push({
					line,
					what: /link/.test(loud[0])
						? "a link as a settings row's press: it is the plain button"
						: "a filled press on a settings row that is not a typed form's Save"
				});
			}
		}
	}

	return found.sort((a, b) => a.line - b.line);
}

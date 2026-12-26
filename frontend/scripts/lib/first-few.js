// What `check_first_few.js` refuses in one file's code: a whole list opened by "Show all", a
// list stepping by hand, and a second step size.

/** Presses that begin "Show all" and open no list in place, with why. */
export const SHOW_ALL_NAMED = {
	'lib/components/organize/DuplicatesPanel.svelte':
		'a filter: "Show all groups" turns back from the ones that need you, on the same list',
	'lib/settings-ui/Importing.search.ts':
		'a link to Browse, and its words say so: "Show all 124 in Browse"'
};

/** Files that may write the step words themselves, with why. */
export const STEP_WORDS_NAMED = {
	'lib/components/common/ShowMore.svelte': 'the one press under a list that opens in place',
	'lib/components/common/Select.svelte':
		'an option row of a listbox, walked to by the arrow keys; it steps by nextStep',
	'lib/components/shell/SearchSuggestions.svelte':
		'an option row of the search listbox, walked to by the arrow keys; it steps by nextStep',
	'lib/components/suggestions/FolderSuggestions.svelte':
		'a sheet of pictures to deselect from, scrolling in its own box; its one press draws every picture left',
	'lib/components/common/EntityRow.svelte':
		'one line of chips cut at the box edge; N is the chips measured past it, which the press wraps into view'
};

/** @param {string} text @param {number} index */
function lineOf(text, index) {
	return text.slice(0, index).split('\n').length;
}

const RULES = [
	{
		what: 'a press that begins "Show all", opening a whole list at once',
		pattern: /(?<![\w-])Show all\b/g,
		named: SHOW_ALL_NAMED,
		instead: 'draw the first few and put ShowMore under them'
	},
	{
		what: 'the step words written by hand ("Show N more", "Show fewer")',
		pattern: /\bShow (?:\{[^}\n]*\}|\$\{[^}\n]*\}|\d[\d,]*) more\b|\bShow fewer\b/g,
		named: STEP_WORDS_NAMED,
		// The DESIGN GALLERY names the presses in its prose.
		skip: /^routes\/design\//,
		instead: 'hold the list in a FirstFew and put ShowMore under it'
	},
	{
		what: 'a second step size (FIRST_FEW multiplied or added to a number, or defined again)',
		pattern: /\bFIRST_FEW\s*[*+]\s*\d|\d\s*[*+]\s*FIRST_FEW\b|\b(?:const|let|var)\s+FIRST_FEW\s*=/g,
		named: { 'lib/components/common/first-few.ts': 'where the one number is set' },
		instead: 'step by stepFrom, from the one number'
	},
	{
		what: 'a step worked out by hand from FIRST_FEW',
		// A number beside it is the second step size above.
		pattern:
			/(?<!\d\s*)\+=?\s*FIRST_FEW\b(?!\s*[*+]\s*\d)|\bFIRST_FEW\s*\+\s*[A-Za-z_$]|\bMath\.min\(\s*FIRST_FEW\b/g,
		named: { 'lib/components/common/first-few.ts': 'where the step is worked out' },
		instead: 'hold the list in a FirstFew, or step by stepFrom and say nextStep'
	}
];

/**
 * @param {string} code the file with its comments taken out
 * @param {string} where its path from `src`
 * @returns {{ line: number, what: string, instead: string }[]}
 */
export function stepFaultsIn(code, where) {
	const found = [];
	for (const rule of RULES) {
		if (where in rule.named || rule.skip?.test(where)) continue;
		for (const match of code.matchAll(rule.pattern)) {
			found.push({ line: lineOf(code, match.index), what: rule.what, instead: rule.instead });
		}
	}
	return found.sort((a, b) => a.line - b.line);
}

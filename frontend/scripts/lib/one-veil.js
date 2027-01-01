const OWNERS = {
	veilClass: ['lib/components/common/Modal.svelte', 'lib/components/common/Veil.svelte'],
	veilLayer: ['lib/components/common/Veil.svelte'],
	dropOffer: ['lib/components/common/DropOffer.svelte']
};

/** @param {string} text @param {number} index */
function lineOf(text, index) {
	return text.slice(0, index).split('\n').length;
}

const RULES = [
	{
		what: 'the class `veil` (the dialog sheet in app.css; it brings its layer and ground along)',
		pattern:
			/\bclass\s*=\s*(?:"[^"]*\bveil\b[^"]*"|'[^']*\bveil\b[^']*'|\{[^}]*\bveil\b[^}]*\})|\bclass:veil\b|(?:^|[\s,}>~+(])\.veil\b(?!-)/gm,
		owners: OWNERS.veilClass
	},
	{
		what: "a veil's ground (`--sift-overlay`), which only the `.veil` rule in app.css reads",
		pattern: /var\(\s*--sift-overlay\s*\)/g,
		owners: []
	},
	{
		what: "a veil's layer (`--z-*-veil`), which only `Veil` names",
		pattern: /--z-[a-z{}]+-veil\b/g,
		owners: OWNERS.veilLayer
	},
	{
		what: "the veil's blur behind an element (`backdrop-filter` at `--blur-veil`)",
		pattern: /backdrop-filter\s*:[^;]*--blur-veil/g,
		owners: []
	},
	{
		what: 'the drop veil or the drop layer, which only `DropOffer` draws',
		pattern: /--sift-drop-veil\b|--z-drop-overlay\b/g,
		owners: OWNERS.dropOffer
	}
];

/** @param {string} code the file with its comments taken out
 * @param {string} where its path from `src`
 * @returns {{ line: number, what: string }[]}
 */
export function handDrawnVeilsIn(code, where) {
	const found = [];
	for (const rule of RULES) {
		if (rule.owners.includes(where)) continue;
		for (const match of code.matchAll(rule.pattern)) {
			found.push({ line: lineOf(code, match.index), what: rule.what });
		}
	}
	return found.sort((a, b) => a.line - b.line);
}

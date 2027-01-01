import { readdir, readFile } from 'node:fs/promises';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, '..');
const SRC = join(root, 'src');

const GENERATED = join(SRC, 'lib/generated');

const GLOBAL_CSS = join(SRC, 'app.css');

function baselineTextBox(css) {
	const found = /(^|\})\s*(input:not\([^)]*\)[^{}]*)\{([^}]*)\}/m.exec(css);
	return found === null ? null : { selector: found[2], body: found[3] };
}

const TEXT_BOX_RULES = [
	{
		what: 'a baseline rule for `input`, as a bare tag rather than inside a component',
		ok: (css) => baselineTextBox(css) !== null
	},
	{
		what: '`textarea` on that baseline, so a multi-line box is dressed like a single-line one',
		ok: (css) => /\btextarea\b/.test(baselineTextBox(css)?.selector ?? '')
	},
	{
		what: 'a ground colour on that baseline, so a box is not the browser white',
		ok: (css) => /background:\s*var\(--/.test(baselineTextBox(css)?.body ?? '')
	},
	{
		what: "a border on that baseline, so a box has this app's edge and not the site's",
		ok: (css) => /border:\s*[^;]*var\(--/.test(baselineTextBox(css)?.body ?? '')
	}
];

const SCROLLBAR_RULES = [
	{
		what: 'scrollbar-width, set to something other than none',
		ok: (css) => {
			const found = /scrollbar-width:\s*([\w-]+)/.exec(css);
			return found !== null && found[1] !== 'none';
		}
	},
	{
		what: 'scrollbar-color, with colours in it',
		ok: (css) => /scrollbar-color:\s*[\w(-]/.test(css)
	},
	{
		what: 'a styled ::-webkit-scrollbar-thumb',
		ok: (css) => /::-webkit-scrollbar-thumb\s*{/.test(css)
	}
];

function withoutComments(css) {
	return css.replace(/\/\*[\s\S]*?\*\//g, '');
}

function commentsBlanked(css) {
	return css.replace(/\/\*[\s\S]*?\*\//g, (block) => block.replace(/[^\n]/g, ' '));
}

const SELECT_COMPONENT = join(SRC, 'lib/components/common/Select.svelte');

const LOOKS_AT = new Set(['.svelte', '.ts', '.js']);

const NATIVE_DIALOGS = ['alert', 'confirm', 'prompt'];

async function* walk(dir) {
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const path = join(dir, entry.name);
		if (path.startsWith(GENERATED)) continue;
		if (entry.isDirectory() && (entry.name === '.svelte-kit' || entry.name === 'node_modules')) {
			continue;
		}
		if (entry.isDirectory()) yield* walk(path);
		else yield path;
	}
}

function owningTag(text, index) {
	for (let at = index; at >= 0; at -= 1) {
		if (text[at] !== '<') continue;
		const rest = text.slice(at + 1, at + 40);
		const name = /^([A-Za-z][\w.-]*)/.exec(rest);
		return name ? name[1] : null;
	}
	return null;
}

function lineOf(text, index) {
	return text.slice(0, index).split('\n').length;
}

const offences = [];

for await (const path of walk(SRC)) {
	if (![...LOOKS_AT].some((ext) => path.endsWith(ext))) continue;

	const text = await readFile(path, 'utf8');
	const where = relative(root, path);

	if (path.endsWith('.svelte')) {
		for (const match of text.matchAll(/\btitle\s*=/g)) {
			const tag = owningTag(text, match.index);
			if (!tag || tag[0] !== tag[0].toLowerCase()) continue;
			offences.push(
				`${where}:${lineOf(text, match.index)}  title= on <${tag}>  ` +
					'(use the tooltip component, and aria-label for assistive technology)'
			);
		}
	}

	for (const name of NATIVE_DIALOGS) {
		const declaresItsOwn = new RegExp(
			`(function\\s+${name}\\s*\\(|(?:const|let|var)\\s+${name}\\s*=)`
		).test(text);

		const pattern = declaresItsOwn
			? new RegExp(`\\bwindow\\.${name}\\s*\\(`, 'g')
			: new RegExp(`(?<![.\\w])(?:window\\.)?${name}\\s*\\(`, 'g');

		for (const match of text.matchAll(pattern)) {
			offences.push(
				`${where}:${lineOf(text, match.index)}  ${name}()  ` + '(use the app dialog or a toast)'
			);
		}
	}

	if (path.endsWith('.svelte') && path !== SELECT_COMPONENT) {
		for (const match of text.matchAll(/<select[\s>]/g)) {
			offences.push(
				`${where}:${lineOf(text, match.index)}  <select>  ` +
					'(use the Select component from $lib/components/common)'
			);
		}
	}

	if (path !== GLOBAL_CSS) {
		for (const match of text.matchAll(
			/scrollbar-width:\s*none|::-webkit-scrollbar\s*{[^}]*display:\s*none/g
		)) {
			offences.push(
				`${where}:${lineOf(text, match.index)}  a hidden scrollbar  ` +
					'(the app styles them globally; hiding one leaves no way to judge how much more there is)'
			);
		}
	}

	if (
		/outline:\s*none/.test(text) &&
		!text.includes('--focus-ring') &&
		!text.includes('--focus-outline')
	) {
		const at = text.search(/outline:\s*none/);
		offences.push(
			`${where}:${lineOf(text, at)}  outline: none with no focus style  ` +
				'(a keyboard user cannot see where they are; use var(--focus-ring))'
		);
	}

	for (const match of commentsBlanked(text).matchAll(/outline\s*:\s*var\(\s*--focus-ring\s*\)/g)) {
		offences.push(
			`${where}:${lineOf(text, match.index)}  outline: var(--focus-ring)  ` +
				'(that token is a box-shadow value; the ring comes from app.css :focus-visible)'
		);
	}
}

{
	const text = withoutComments(await readFile(GLOBAL_CSS, 'utf8'));
	for (const rule of SCROLLBAR_RULES) {
		if (rule.ok(text)) continue;
		offences.push(
			`${relative(root, GLOBAL_CSS)}  no ${rule.what}  ` +
				"(scrollbars fall back to the operating system's, in its colours and its proportions)"
		);
	}
	for (const rule of TEXT_BOX_RULES) {
		if (rule.ok(text)) continue;
		offences.push(
			`${relative(root, GLOBAL_CSS)}  no ${rule.what}  ` +
				'(every text box in the app falls back to the browser white, and the only ones that ' +
				'do not are the ones that happen to sit inside a component that dresses them)'
		);
	}
}

if (offences.length > 0) {
	console.error("The browser's own chrome is showing through:\n");
	for (const offence of offences) console.error(`  ${offence}`);
	console.error(
		"\nEverything the user can see wears this app's look. A native tooltip, a native dialog " +
			'or an unstyled focus ring is the operating system drawing part of the interface, in a ' +
			'typeface and a shape nobody here chose.'
	);
	process.exit(1);
}

console.log('ok   no native browser chrome');

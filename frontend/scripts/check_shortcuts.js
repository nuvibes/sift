import { readFile } from 'node:fs/promises';

import { everyFile, fromSource, ratchet, recorded, SOURCE } from './lib/tree.js';

const PRIMITIVES = 'lib/components/common/';

const DRAWN_ON_PURPOSE = 'routes/design/';

const DECLARED_ONCE = new Set(['Escape']);

const APP_WIDE_TAG = /<svelte:(?:window|document|body)\b[^>]*>/g;

const HANDLER_ATTRIBUTE = /on(?:keydown|keyup|keydowncapture|keyupcapture)=\{([A-Za-z_$][\w$]*)\}/g;

const HANDLER_SHORTHAND = /\{(on(?:keydown|keyup|keydowncapture|keyupcapture))\}/g;

const HANDLER_LISTENER =
	/(?:window|document)\.addEventListener\(\s*['"]key(?:down|up)['"]\s*,\s*([A-Za-z_$][\w$]*)/g;

function keysComparedIn(body) {
	const found = new Set();
	for (const [, key] of body.matchAll(/\.key\s*(?:===|!==|==|!=)\s*['"]([^'"]*)['"]/g)) {
		found.add(key);
	}
	for (const [, key] of body.matchAll(/['"]([^'"]*)['"]\s*(?:===|!==|==|!=)\s*[\w.]*\.key\b/g)) {
		found.add(key);
	}
	if (/\.key\s*\)/.test(body) && /\/\^?\[/.test(body)) found.add('(a pattern)');
	for (const [, key] of body.matchAll(/\bcase\s+['"]([^'"]*)['"]\s*:/g)) found.add(key);
	return found;
}

function bodyOf(source, name) {
	const start = source.search(
		new RegExp(`(?:function\\s+${name}\\s*\\(|(?:const|let)\\s+${name}\\s*=\\s*(?:async\\s*)?\\()`)
	);
	if (start === -1) return null;
	const open = source.indexOf('{', start);
	if (open === -1) return null;
	let depth = 0;
	for (let at = open; at < source.length; at += 1) {
		if (source[at] === '{') depth += 1;
		else if (source[at] === '}') {
			depth -= 1;
			if (depth === 0) return source.slice(open, at + 1);
		}
	}
	return null;
}

const KNOWN_POSITIVE = `
<script>
	function planted(event) {
		if (event.key === 'q') act();
		if ('w' === event.key) act();
		switch (event.key) {
			case 'e':
				act();
		}
		if (event.key === 'Escape') shut();
	}
	function shorthanded(event) {
		if (event.key === 'r') act();
	}
</script>
<svelte:window onkeydown={planted} />
<svelte:document {onkeydown} />
`;

function handlersIn(source) {
	const handlers = new Set();
	for (const [tag] of source.matchAll(APP_WIDE_TAG)) {
		for (const [, name] of tag.matchAll(HANDLER_ATTRIBUTE)) handlers.add(name);
		for (const [, name] of tag.matchAll(HANDLER_SHORTHAND)) handlers.add(name);
	}
	for (const [, name] of source.matchAll(HANDLER_LISTENER)) handlers.add(name);
	return handlers;
}

function proveTheRulesStillWork() {
	const body = bodyOf(KNOWN_POSITIVE, 'planted');
	if (body === null) {
		throw new Error("the known positive's handler could not be found: bodyOf is broken");
	}
	const seen = keysComparedIn(body);
	for (const key of ['q', 'w', 'e']) {
		if (!seen.has(key)) {
			throw new Error(`the known positive's ${key} was not seen: keysComparedIn is broken`);
		}
	}
	if (![...seen].filter((key) => !DECLARED_ONCE.has(key)).length) {
		throw new Error('the known positive counted nothing at all');
	}
	if (!seen.has('Escape')) {
		throw new Error('Escape was not even seen: the exemption is doing nothing');
	}
	const handlers = handlersIn(KNOWN_POSITIVE);
	for (const name of ['planted', 'onkeydown']) {
		if (!handlers.has(name)) {
			throw new Error(`the known positive's ${name} binding was not seen: it is unwatched`);
		}
	}
}

proveTheRulesStillWork();

const undeclared = [];
const unreadable = [];

for (const path of await everyFile(SOURCE, ['.svelte', '.ts'])) {
	const where = fromSource(path);
	if (where.includes(PRIMITIVES) || where.startsWith(DRAWN_ON_PURPOSE)) continue;
	if (where.endsWith('.test.ts') || where.endsWith('.svelte.test.ts')) continue;
	if (where === 'lib/shell/shortcuts.ts') continue;

	const source = await readFile(path, 'utf8');
	for (const name of handlersIn(source)) {
		const body = bodyOf(source, name);
		if (body === null) {
			unreadable.push(`${where}: ${name}`);
			continue;
		}
		const compared = [...keysComparedIn(body)].filter((key) => !DECLARED_ONCE.has(key));
		for (const key of compared) undeclared.push(`${where}: ${name} reads ${key}`);
	}
}

const found = undeclared.length;

if (unreadable.length > 0) {
	console.error('These app-wide key handlers could not be read, so nothing is counting them:');
	for (const one of unreadable.sort()) console.error(`  ${one}`);
	console.error(
		'\nGive the handler a name this can find, or declare its keys in $lib/shell/shortcuts.'
	);
	process.exit(1);
}

const complaint = await ratchet('shortcuts', 'undeclared', found, {
	what: 'undeclared app-wide shortcut(s)',
	instead:
		'Each of these reads a key the shortcut list does not know about. Declare it in\n' +
		'    $lib/shell/shortcuts and ask matches(event, id) instead of comparing the key here.',
	offenders: undeclared.sort()
});

if (complaint) {
	console.error(complaint);
	process.exit(1);
}

console.log(
	`Undeclared app-wide shortcuts: ${found} (baseline ${(await recorded('shortcuts')).undeclared}).`
);
if (found > 0) {
	for (const one of undeclared.sort()) console.log(`  still to declare: ${one}`);
}

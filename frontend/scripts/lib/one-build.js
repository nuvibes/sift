// What `check_one_build.js` refuses, as a function of the built files (path from the output folder
// to text; '' for a file that is not text), so the unit suite can hand it a made-up build.

const SHELL = 'index.html';
const VERSION = '_app/version.json';
const IMMUTABLE = '_app/immutable/';
const GLOBAL = /__sveltekit_[a-z0-9]+/g;
const SHELL_VERSION = /\bversion:\s*"([^"]*)"/;
/** A path in quotes or in a CSS url(): relative to the file, or absolute from the output's root. */
const REFERENCE = /["'`(]((?:\.\.?\/|\/_app\/)[^"'`()\s?#]+\.[a-z0-9]+)(?=[?#]?[^"'`()\s]*["'`)])/g;

/** @param {string} from @param {string} to */
function resolve(from, to) {
	const parts = to.startsWith('/') ? [] : from.split('/').slice(0, -1);
	for (const piece of to.replace(/^\//, '').split('/')) {
		if (piece === '..') parts.pop();
		else if (piece !== '.') parts.push(piece);
	}
	return parts.join('/');
}

/** @param {Map<string, string>} files */
function globals(files) {
	/** @type {Map<string, string>} */
	const seen = new Map();
	for (const [name, text] of files) {
		for (const id of text.match(GLOBAL) ?? []) if (!seen.has(id)) seen.set(id, name);
	}
	return seen;
}

/** @param {Map<string, string>} files */
function versions(files) {
	const shell = files.get(SHELL)?.match(SHELL_VERSION)?.[1];
	let recorded;
	try {
		recorded = JSON.parse(files.get(VERSION) ?? 'null')?.version;
	} catch {
		recorded = undefined;
	}
	if (shell === undefined) return [`${SHELL} names no version`];
	if (shell !== recorded) return [`${SHELL} is version ${shell}, ${VERSION} says ${recorded}`];
	return [];
}

/** Walks the imports from the shell; every file named must exist, and every immutable one be named.
 * @param {Map<string, string>} files */
function reach(files) {
	const faults = [];
	const reached = new Set([SHELL]);
	const pending = [SHELL];
	while (pending.length > 0) {
		const from = /** @type {string} */ (pending.pop());
		for (const match of (files.get(from) ?? '').matchAll(REFERENCE)) {
			const target = resolve(from, match[1]);
			if (!target.startsWith(IMMUTABLE) || reached.has(target)) continue;
			reached.add(target);
			if (files.has(target)) pending.push(target);
			else faults.push(`${from} loads ${target}, which is not there`);
		}
	}
	for (const name of files.keys()) {
		if (name.startsWith(IMMUTABLE) && !reached.has(name)) {
			faults.push(`${name} is loaded by nothing the page loads`);
		}
	}
	return faults;
}

/** Every reason these files are not one build; empty when they are.
 * @param {Map<string, string>} files */
export function oneBuild(files) {
	if (!files.has(SHELL)) return [`no ${SHELL}: nothing was built`];
	const ids = globals(files);
	const faults = [];
	if (ids.size !== 1) {
		const named = [...ids].map(([id, where]) => `${id} (${where})`).join(', ');
		faults.push(`the page needs one SvelteKit global and the build names ${ids.size}: ${named}`);
	}
	return [...faults, ...versions(files), ...reach(files)];
}

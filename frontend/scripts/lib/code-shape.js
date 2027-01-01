import { posix } from 'node:path';

import ts from 'typescript';

import { withoutComments } from './tree.js';

export const MODULE_CODE_LINES = 800;
export const TEST_FILE_LINES = 2000;
export const FUNCTION_BRANCHES = 20;

export const MAPS = ['module_code_lines', 'function_branches', 'test_file_lines'];

const COUNTS = ['module_code_lines', 'function_branches', 'test_file_lines'];

const AN_IMPORT = /^[ \t]*import\s[^;]*;[ \t]*$/gm;

/** @param {string} text
 * @returns {{ lines: number, code: number }}
 */
export function measure(text) {
	const code = withoutComments(text)
		.replace(AN_IMPORT, '')
		.split('\n')
		.filter((line) => line.trim()).length;
	return { lines: text.split('\n').length - (text.endsWith('\n') ? 1 : 0), code };
}

const ONE_MORE_PATH = new Set([
	ts.SyntaxKind.IfStatement,
	ts.SyntaxKind.ConditionalExpression,
	ts.SyntaxKind.ForStatement,
	ts.SyntaxKind.ForInStatement,
	ts.SyntaxKind.ForOfStatement,
	ts.SyntaxKind.WhileStatement,
	ts.SyntaxKind.DoStatement,
	ts.SyntaxKind.CatchClause,
	ts.SyntaxKind.CaseClause
]);

const SHORT_CIRCUITS = new Set([
	ts.SyntaxKind.AmpersandAmpersandToken,
	ts.SyntaxKind.BarBarToken,
	ts.SyntaxKind.QuestionQuestionToken,
	ts.SyntaxKind.AmpersandAmpersandEqualsToken,
	ts.SyntaxKind.BarBarEqualsToken,
	ts.SyntaxKind.QuestionQuestionEqualsToken
]);

const ANONYMOUS = '(anonymous)';
const SCRIPT_BLOCK = /<script\b[^>]*>([\s\S]*?)<\/script>/g;

/** @param {ts.Node} node */
const addsPath = (node) =>
	ONE_MORE_PATH.has(node.kind) ||
	(ts.isBinaryExpression(node) && SHORT_CIRCUITS.has(node.operatorToken.kind));

/** @param {ts.Node | undefined} holder
 * @returns {ts.Node | undefined}
 */
const givenTo = (holder) =>
	holder &&
	(ts.isVariableDeclaration(holder) ||
		ts.isPropertyAssignment(holder) ||
		ts.isPropertyDeclaration(holder))
		? holder.name
		: undefined;

/** @param {ts.Node} node
 * @returns {string}
 */
function nameOf(node) {
	if (ts.isConstructorDeclaration(node)) return 'constructor';
	const holder = node.parent;
	const named =
		/** @type {{ name?: ts.Node }} */ (node).name ??
		givenTo(holder) ??
		(holder && ts.isCallExpression(holder) ? givenTo(holder.parent) : undefined);
	const text = named && /** @type {{ text?: string }} */ (named).text;
	return text || ANONYMOUS;
}

/** @param {string} text a module's source, or a component's script
 * @returns {[string, number][]} `[qualified name, complexity]`, a repeated name numbered from its second
 */
function functionsIn(text) {
	const source = ts.createSourceFile('x.ts', text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
	/** @type {[string, { count: number }][]} */
	const found = [];
	/**
	 * @param {ts.Node} node
	 * @param {string} scope
	 * @param {{ count: number } | null} tally
	 */
	const visit = (node, scope, tally) => {
		let inner = scope;
		let mine = tally;
		if (ts.isClassLike(node) && node.name) inner = `${scope}${node.name.text}.`;
		else if (ts.isFunctionLike(node) && /** @type {{ body?: ts.Node }} */ (node).body) {
			const name = nameOf(node);
			mine = { count: 1 };
			found.push([`${scope}${name}`, mine]);
			if (name !== ANONYMOUS) inner = `${scope}${name}.`;
		}
		if (mine && addsPath(node)) mine.count += 1;
		ts.forEachChild(node, (child) => visit(child, inner, mine));
	};
	visit(source, '', null);
	return found.map(([name, tally]) => [name, tally.count]);
}

/** @param {string} path
 * @param {string} text
 * @returns {Record<string, number>}
 */
export function branchesIn(path, text) {
	const scripts = path.endsWith('.svelte')
		? [...text.matchAll(SCRIPT_BLOCK)].map(([, script]) => script)
		: [text];
	/** @type {Record<string, number>} */
	const found = {};
	for (const script of scripts)
		for (const [name, count] of functionsIn(script)) {
			let key = name;
			for (let seen = 2; key in found; seen += 1) key = `${name}#${seen}`;
			found[key] = count;
		}
	return found;
}

/** @param {Record<string, Record<string, number>>} shape
 * @param {string} path
 * @param {string} text
 * @param {boolean} isTest
 */
export function addFile(shape, path, text, isTest) {
	const found = measure(text);
	if (isTest) {
		if (found.lines > TEST_FILE_LINES) shape.test_file_lines[path] = found.lines;
	} else {
		if (found.code > MODULE_CODE_LINES) shape.module_code_lines[path] = found.code;
		for (const [name, count] of Object.entries(branchesIn(path, text)))
			if (count > FUNCTION_BRANCHES) shape.function_branches[`${path}::${name}`] = count;
	}
}

const SPECIFIER = /\b(?:from|import)\s*\(?\s*['"]([^'"\n]+)['"]/g;

/** @param {string} where the file's path from `src/lib`, with forward slashes
 * @param {string} text
 * @param {Set<string>} folders the folders at the top of `src/lib`, which a bare name may be
 * @returns {string[]}
 */
export function looseImports(where, text, folders) {
	/** @type {string[]} */
	const found = [];
	for (const [, specifier] of text.matchAll(SPECIFIER)) {
		const bare = specifier.split('?')[0];
		let inLib;
		if (bare === '$lib') inLib = '';
		else if (bare.startsWith('$lib/')) inLib = bare.slice('$lib/'.length);
		else if (bare.startsWith('./') || bare.startsWith('../'))
			inLib = posix.join(posix.dirname(where), bare);
		else continue;
		if (inLib.includes('/') || inLib.startsWith('..') || folders.has(inLib)) continue;
		found.push(specifier);
	}
	return found;
}

const baseName = (/** @type {string} */ key) =>
	(key.split('::')[1] ?? '').split('#')[0].split('.').pop();

const sameFunction = (/** @type {string} */ a, /** @type {string} */ b) =>
	baseName(a) === baseName(b);

/** @returns {Record<string, Record<string, number>>} */
export const emptyShape = () => Object.fromEntries(MAPS.map((name) => [name, {}]));

/** @param {{ lib_top_level?: number } & Record<string, any>} recorded
 * @param {Record<string, Record<string, number>>} now
 * @param {number} libTopLevel
 */
export function compareShape(recorded, now, libTopLevel) {
	/** @type {string[]} */ const rose = [];
	/** @type {string[]} */ const added = [];
	/** @type {string[]} */ const fell = [];
	const top = recorded.lib_top_level ?? 0;
	if (libTopLevel > top) rose.push(`lib_top_level: ${libTopLevel} files, recorded ${top}`);
	else if (libTopLevel < top) fell.push(`lib_top_level: ${libTopLevel} files, recorded ${top}`);

	for (const name of COUNTS) {
		const was = recorded[name] ?? {};
		const gone = Object.keys(was).filter((path) => !(path in now[name]));
		for (const [path, value] of Object.entries(now[name])) {
			if (path in was) {
				if (value > was[path]) rose.push(`${name} ${path}: ${value}, recorded ${was[path]}`);
				else if (value < was[path]) fell.push(`${name} ${path}: ${value}, recorded ${was[path]}`);
				continue;
			}
			const from = gone.findIndex(
				(old) => name === 'function_branches' && sameFunction(old, path) && was[old] >= value
			);
			if (from < 0) added.push(`${name} ${path}: ${value}, over the line and not recorded`);
			else fell.push(`${name} ${path}: moved from ${gone.splice(from, 1)[0]}`);
		}
		for (const path of gone) fell.push(`${name} ${path}: under the line, recorded ${was[path]}`);
	}

	return { rose, added, fell };
}

/** @param {Record<string, Record<string, number>>} now
 * @param {number} libTopLevel
 */
export function asRecord(now, libTopLevel) {
	return {
		lib_top_level: libTopLevel,
		...Object.fromEntries(
			MAPS.map((name) => [
				name,
				Object.fromEntries(Object.entries(now[name]).sort(([a], [b]) => (a < b ? -1 : 1)))
			])
		)
	};
}

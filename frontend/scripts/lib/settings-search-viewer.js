// Which settings a pane draws for an admin only, read from its markup. See
// `check_settings_search_fits_the_viewer.js`.

import { parse } from 'svelte/compiler';

import { namesIn, said, scriptNames, wordsOf } from './settings-search-covers.js';
import { withoutComments } from './tree.js';

/**
 * @typedef {{ type: string, start: number, end: number, [key: string]: any }} Node
 * @typedef {{ name?: string, id?: string, file: string, line: number, admin: boolean }} Drawing
 * @typedef {(module: string) => Record<string, unknown>} Load
 * @typedef {{ name: string, section: string, key?: string, show?: string, admin?: boolean }} Entry
 */

/** The session's own answers that are true for an admin and for nobody else. */
const ADMIN_ANSWERS = new Set(['isAdmin', 'adminUnlocked']);

/**
 * Whether `test` having this `outcome` proves the viewer is an admin. Anything not understood
 * proves nothing, so it reads as drawn for everybody.
 * `constants` are the script's own, by name.
 * @type {(test: Node, outcome: boolean, constants?: Map<string, Node>, hops?: number) => boolean}
 */
export function provesAdmin(test, outcome, constants = new Map(), hops = 0) {
	const again = (/** @type {Node} */ one, side = outcome) =>
		provesAdmin(one, side, constants, hops + 1);
	if (hops > 20) return false;
	if (test.type === 'UnaryExpression' && test.operator === '!')
		return again(test.argument, !outcome);
	if (test.type === 'LogicalExpression' && test.operator !== '??') {
		const sides = [test.left, test.right].map((one) => again(one));
		/* `a && b` being true means both are; being false says only that one of them is not. */
		return (test.operator === '&&') === outcome ? sides.some(Boolean) : sides.every(Boolean);
	}
	if (test.type === 'Identifier') {
		const value = constants.get(test.name);
		return value !== undefined && again(value);
	}
	return (
		outcome &&
		test.type === 'MemberExpression' &&
		test.object.name === 'session' &&
		ADMIN_ANSWERS.has(test.property.name)
	);
}

/** Every node under one, itself first. @type {(node: any) => Generator<Node>} */
function* nodesUnder(node) {
	if (Array.isArray(node)) {
		for (const one of node) yield* nodesUnder(one);
	} else if (node !== null && typeof node === 'object') {
		if (typeof node.type === 'string') yield node;
		for (const [key, value] of Object.entries(node)) {
			if (key !== 'loc' && typeof value === 'object') yield* nodesUnder(value);
		}
	}
}

/** @type {(script: any) => Map<string, Node>} */
function constantsIn(script) {
	const constants = new Map();
	for (const line of script?.content.body ?? []) {
		if (line.type !== 'VariableDeclaration' || line.kind !== 'const') continue;
		for (const { id, init } of line.declarations) {
			if (id.type !== 'Identifier' || !init) continue;
			const derived = init.type === 'CallExpression' && init.callee.name === '$derived';
			constants.set(id.name, derived ? init.arguments[0] : init);
		}
	}
	return constants;
}

/**
 * What one pane file draws itself, and the sibling components it draws, each with whether only an
 * admin reaches it.
 * @type {(file: string, source: string, load: Load) => { drawings: Drawing[], children: { file: string, admin: boolean }[] }}
 */
export function drawnBy(file, source, load) {
	const tree = parse(source, { modern: true });
	const nodes = [...nodesUnder(tree.fragment)];
	const constants = constantsIn(tree.instance);
	const snippets = nodes.filter((node) => node.type === 'SnippetBlock');
	const branches = nodes
		.filter((node) => node.type === 'IfBlock')
		.flatMap((node) =>
			[
				{ body: node.consequent, admin: provesAdmin(node.test, true, constants) },
				{ body: node.alternate, admin: provesAdmin(node.test, false, constants) }
			].filter(({ body, admin }) => admin && body?.nodes.length > 0)
		)
		.map(({ body }) => ({ start: body.nodes[0].start, end: body.nodes.at(-1).end }));

	/** @type {(at: number, inside?: Node[]) => boolean} */
	const adminAt = (at, inside = []) => {
		if (branches.some((one) => one.start <= at && at < one.end)) return true;
		/* A snippet is drawn where it is rendered, not where it is written. */
		return snippets.some((snippet) => {
			if (at < snippet.start || at >= snippet.end || inside.includes(snippet)) return false;
			const renders = nodes.filter(
				(node) =>
					node.type === 'RenderTag' && node.expression.callee?.name === snippet.expression.name
			);
			return renders.length > 0 && renders.every((one) => adminAt(one.start, [...inside, snippet]));
		});
	};

	const names = scriptNames(source);
	const lineOf = (/** @type {number} */ at) => source.slice(0, at).split('\n').length;
	/** @type {Drawing[]} */
	const drawings = [];
	for (const drawn of namesIn(source)) {
		const name = wordsOf(drawn, names, load);
		if (name) drawings.push({ name, file, line: drawn.line, admin: adminAt(drawn.at) });
	}
	for (const node of nodes) {
		if (node.type !== 'Attribute' || node.name !== 'id' || node.value === true) continue;
		const value = [node.value].flat()[0];
		const id = wordsOf(
			value.type === 'Text'
				? { literal: value.data }
				: { expression: source.slice(value.expression.start, value.expression.end) },
			names,
			load
		);
		if (id) drawings.push({ id, file, line: lineOf(node.start), admin: adminAt(node.start) });
	}

	const imports = new Map(
		[
			...withoutComments(source).matchAll(
				/import (\w+)[^;']*from '(?:\.|\$lib\/settings-ui)\/(\w+\.svelte)'/g
			)
		].map((found) => [found[1], found[2]])
	);
	const children = nodes
		.filter((node) => node.type === 'Component' && imports.has(node.name))
		.map((node) => ({
			file: /** @type {string} */ (imports.get(node.name)),
			admin: adminAt(node.start)
		}));
	return { drawings, children };
}

/**
 * Everything a pane draws, through every settings component it is made of. `admin` is whether only
 * an admin reaches this file.
 * @type {(file: string, read: (file: string) => string, load: Load, admin?: boolean, above?: string[]) => Drawing[]}
 */
export function everythingDrawnBy(file, read, load, admin = false, above = []) {
	if (above.includes(file)) return [];
	const { drawings, children } = drawnBy(file, read(file), load);
	return [
		...drawings.map((one) => ({ ...one, admin: admin || one.admin })),
		...children.flatMap((child) =>
			everythingDrawnBy(child.file, read, load, admin || child.admin, [...above, file])
		)
	];
}

/** The component of each section, by `SettingsPane.svelte`. @type {(source: string) => Map<string, string>} */
export function panesOf(source) {
	const panes = new Map();
	const markup = source.replace(/<!--[\s\S]*?-->/g, '');
	for (const found of markup.matchAll(/showing === '([\w-]+)'\}([\s\S]*?)(?=\{:else|\{\/if)/g)) {
		const component = /<([A-Z]\w*) \/>/.exec(found[2])?.[1];
		if (component) panes.set(found[1], `${component}.svelte`);
	}
	return panes;
}

/**
 * Who one entry is drawn for: `null` where the pane's markup draws neither its name nor its key.

 * @type {(entry: { name: string, key?: string }, drawings: Drawing[]) => { admin: boolean, at: Drawing } | null}
 */
export function drawnFor(entry, drawings) {
	const named = drawings.filter((one) => one.name && said(one.name) === said(entry.name));
	const found = named.length > 0 ? named : drawings.filter((one) => one.id && one.id === entry.key);
	if (found.length === 0) return null;
	const everybody = found.find((one) => !one.admin);
	return { admin: everybody === undefined, at: everybody ?? found[0] };
}

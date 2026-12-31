// What `check_message_length.js` reads: the words a confirm, a dialog's lead, an empty state and a
// notice show before "More about this" is opened, joined the way the screen joins them.
//
// A message is often several strings: a copy module's sentence, a ternary's two arms, a template
// around a count. So a value is followed to where its words are written and every way it can read
// is handed back. A substitution it cannot follow is a gap, one word of data; a sentence made only
// of gaps cannot be counted, and the message is reported as assembled at run time.

import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { parse } from 'svelte/compiler';
import ts from 'typescript';

import { loadVocabulary } from './vocabulary.js';
import { SOURCE } from './tree.js';

/** What each component shows, by which prop or which children, and under what kind. */
export const MESSAGES = {
	ConfirmDialog: { kind: 'confirm', props: ['consequence'], snippet: 'extra' },
	Modal: { kind: 'dialog', props: ['description'] },
	Empty: { kind: 'empty', children: true },
	Note: { kind: 'notice', children: true },
	ShellBanner: { kind: 'notice', children: true },
	// A failure's sentence is mostly the server's refusal, which the server's own test holds.
	Problem: {
		kind: 'notice',
		props: ['message'],
		handedIn: 'tests/gates/test_refusals_are_three_sentences.py'
	}
};

/** A substitution nobody can read from the source: data, counted as one word. */
export const GAP = '\u2060';
/** Where one block of markup ends and the next starts: a sentence ends there. */
const BLOCK = '\u2029';
/** Readings kept per message, so nested ternaries cannot explode. */
const MOST_READINGS = 32;
/** How far a value is followed through names and calls. */
const DEEPEST = 8;

const BLOCK_ELEMENTS = /^(?:p|div|li|ul|ol|section|h\d|br)$/;
/** Components whose text is part of the message they sit in. Any other is a control. */
const TEXT_COMPONENTS = new Set(['Note']);
const CHILDREN = [
	'fragment',
	'consequent',
	'alternate',
	'body',
	'fallback',
	'pending',
	'then',
	'catch'
];

/** @param {string[]} left @param {string[]} right */
const join2 = (left, right) => left.flatMap((a) => right.map((b) => a + b)).slice(0, MOST_READINGS);

/** @param {string[][]} lists */
const joinAll = (lists) => lists.reduce((all, one) => join2(all, one), ['']);

/** @param {string[][]} lists */
const either = (lists) => [...new Set(lists.flat())].slice(0, MOST_READINGS);

/** @param {string[]} inner */
const asBlock = (inner) => join2(join2([BLOCK], inner), [BLOCK]);

/** A module's source by its import specifier, from the file `from`, or null. @type {(specifier: string, from: string) => { path: string, source: string } | null} */
function moduleAt(specifier, from) {
	const base = specifier.startsWith('$lib/')
		? join(SOURCE, 'lib', specifier.slice(5))
		: specifier.startsWith('.')
			? resolve(dirname(from), specifier)
			: null;
	if (!base) return null;
	for (const tail of ['', '.ts', '.js', '.svelte.ts', '/index.ts', '/index.js']) {
		try {
			return { path: base + tail, source: readFileSync(base + tail, 'utf8') };
		} catch {
			/* the next spelling */
		}
	}
	return null;
}

/** @type {Map<string, ts.SourceFile>} */
const parsed = new Map();

/** @param {string} path @param {string} source */
function sourceFile(path, source) {
	let file = parsed.get(path);
	if (!file || file.text !== source) {
		file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
		parsed.set(path, file);
	}
	return file;
}

/** @typedef {{ path: string, files: ts.SourceFile[] }} Scope */
/** @typedef {{ node: ts.Node, scope: Scope }} Found */

/** A name that is a parameter of the function it is used in: a value only the caller knows. */
const UNKNOWN = Object.freeze({
	node: /** @type {ts.Node} */ (/** @type {unknown} */ (null)),
	scope: /** @type {Scope} */ (/** @type {unknown} */ (null))
});

/**
 * The first node under `root` that `pick` answers for, not looking inside nested functions.
 *
 * @template T
 * @param {ts.Node} root
 * @param {(node: ts.Node) => T | null | undefined} pick
 * @returns {T | null}
 */
function firstIn(root, pick) {
	/** @type {T | null} */
	let found = null;
	/** @param {ts.Node} node */
	const visit = (node) => {
		if (found !== null || (node !== root && ts.isFunctionLike(node))) return;
		const one = pick(node);
		if (one !== null && one !== undefined) found = one;
		else ts.forEachChild(node, visit);
	};
	visit(root);
	return found;
}

/** Where a name is declared in the function using it: a parameter (`UNKNOWN`) or a local `const`. @type {(used: ts.Identifier, scope: Scope) => Found | null} */
function local(used, scope) {
	for (let at = used.parent; at && !ts.isSourceFile(at); at = at.parent) {
		if (!ts.isFunctionLike(at)) continue;
		if (at.parameters.some((one) => ts.isIdentifier(one.name) && one.name.text === used.text)) {
			return UNKNOWN;
		}
		const found = firstIn(at, (node) =>
			ts.isVariableDeclaration(node) &&
			ts.isIdentifier(node.name) &&
			node.name.text === used.text &&
			node.initializer
				? { node: node.initializer, scope }
				: null
		);
		if (found) return found;
	}
	return null;
}

/** Where `name` is declared in a scope: a value, a function, or an import followed to its module. @type {(name: string, scope: Scope, depth: number) => Found | null} */
function declared(name, scope, depth) {
	if (depth > DEEPEST) return null;
	for (const file of scope.files) {
		/** @type {Found | null} */
		let found = null;
		/** @param {ts.Node} node */
		const visit = (node) => {
			if (found) return;
			if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.name.text === name) {
				if (node.initializer) found = { node: node.initializer, scope };
			} else if (ts.isFunctionDeclaration(node) && node.name?.text === name) {
				found = { node, scope };
			} else if (ts.isImportDeclaration(node)) {
				found = imported(node, name, scope, depth);
			} else ts.forEachChild(node, visit);
		};
		visit(file);
		if (found) return found;
	}
	return null;
}

/** @type {(node: ts.ImportDeclaration, name: string, scope: Scope, depth: number) => Found | null} */
function imported(node, name, scope, depth) {
	const named = node.importClause?.namedBindings;
	if (!ts.isStringLiteral(node.moduleSpecifier) || !named || !ts.isNamedImports(named)) return null;
	const one = named.elements.find((element) => element.name.text === name);
	return one
		? exported((one.propertyName ?? one.name).text, node.moduleSpecifier.text, scope, depth)
		: null;
}

/** What a module exports under `name`, through `export ... from` too. @type {(name: string, specifier: string, from: Scope, depth: number) => Found | null} */
function exported(name, specifier, from, depth) {
	const module = moduleAt(specifier, from.path);
	if (!module) return null;
	const scope = { path: module.path, files: [sourceFile(module.path, module.source)] };
	const own = declared(name, scope, depth + 1);
	if (own) return own;
	for (const statement of scope.files[0].statements) {
		if (!ts.isExportDeclaration(statement) || !statement.moduleSpecifier) continue;
		if (!ts.isStringLiteral(statement.moduleSpecifier)) continue;
		const clause = statement.exportClause;
		const names =
			clause && ts.isNamedExports(clause) ? clause.elements.map((one) => one.name.text) : null;
		if (names !== null && !names.includes(name)) continue;
		const further = exported(name, statement.moduleSpecifier.text, scope, depth + 1);
		if (further) return further;
	}
	return null;
}

/** What a function returns, every way. @type {(fn: ts.Node, scope: Scope, depth: number) => string[] | null} */
function returns(fn, scope, depth) {
	if (ts.isArrowFunction(fn) && !ts.isBlock(fn.body)) return readValue(fn.body, scope, depth + 1);
	/** @type {string[][]} */
	const found = [];
	/** @param {ts.Node} node */
	const visit = (node) => {
		if (node !== fn && ts.isFunctionLike(node)) return;
		if (ts.isReturnStatement(node) && node.expression) {
			const one = readValue(node.expression, scope, depth + 1);
			if (one) found.push(one);
		}
		ts.forEachChild(node, visit);
	};
	visit(fn);
	return found.length ? either(found) : null;
}

/** @param {ts.Node} node */
function bare(node) {
	let value = node;
	while (
		ts.isAsExpression(value) ||
		ts.isSatisfiesExpression(value) ||
		ts.isParenthesizedExpression(value) ||
		ts.isNonNullExpression(value)
	) {
		value = value.expression;
	}
	return value;
}

/** @param {ts.Node} node */
const isPath = (node) =>
	ts.isIdentifier(node) ||
	ts.isPropertyAccessExpression(node) ||
	ts.isElementAccessExpression(node);

/** The object or function a name or a property path stands for, or null. @type {(node: ts.Expression, scope: Scope, depth: number) => Found | null} */
function target(node, scope, depth) {
	if (depth > DEEPEST) return null;
	node = /** @type {ts.Expression} */ (bare(node));
	if (ts.isIdentifier(node)) {
		const found = local(node, scope) ?? declared(node.text, scope, depth);
		if (!found || found === UNKNOWN) return null;
		const value = bare(found.node);
		// `const COPY = PANE.partners`: the name stands for what that path holds.
		if (isPath(value)) return target(/** @type {ts.Expression} */ (value), found.scope, depth + 1);
		return { node: value, scope: found.scope };
	}
	const key = ts.isPropertyAccessExpression(node)
		? node.name.text
		: ts.isElementAccessExpression(node) && ts.isStringLiteral(node.argumentExpression)
			? node.argumentExpression.text
			: null;
	if (key === null) return null;
	const holder = objectOf(
		target(/** @type {ts.PropertyAccessExpression} */ (node).expression, scope, depth + 1),
		depth
	);
	return holder ? propertyOf(holder, key) : null;
}

/** @type {(holder: { node: ts.ObjectLiteralExpression, scope: Scope }, key: string) => Found | null} */
function propertyOf(holder, key) {
	for (const property of holder.node.properties) {
		const name = property.name;
		if (!name || !(ts.isIdentifier(name) || ts.isStringLiteral(name)) || name.text !== key)
			continue;
		if (ts.isPropertyAssignment(property)) {
			return { node: bare(property.initializer), scope: holder.scope };
		}
		if (ts.isMethodDeclaration(property)) return { node: property, scope: holder.scope };
	}
	return null;
}

/** The object literal a value is, through `$derived(...)`, a ternary and a call that returns one. @type {(found: Found | null, depth: number) => { node: ts.ObjectLiteralExpression, scope: Scope } | null} */
function objectOf(found, depth) {
	if (!found || depth > DEEPEST) return null;
	const { node, scope } = found;
	if (ts.isObjectLiteralExpression(node)) return { node, scope };
	if (ts.isConditionalExpression(node)) {
		return (
			objectOf({ node: node.whenTrue, scope }, depth + 1) ??
			objectOf({ node: node.whenFalse, scope }, depth + 1)
		);
	}
	if (!ts.isCallExpression(node)) return null;
	if (node.expression.getText() === '$derived' && node.arguments[0]) {
		return objectOf({ node: node.arguments[0], scope }, depth + 1);
	}
	const fn = target(node.expression, scope, depth + 1);
	if (!fn || !ts.isFunctionLike(fn.node)) return null;
	const returned = firstIn(fn.node, (inner) =>
		ts.isReturnStatement(inner) && inner.expression ? inner.expression : null
	);
	return returned ? objectOf({ node: returned, scope: fn.scope }, depth + 1) : null;
}

/** Every way an expression can read, or null when none of it can be read from the source. @type {(node: ts.Node, scope: Scope, depth?: number) => string[] | null} */
export function readValue(node, scope, depth = 0) {
	if (depth > DEEPEST) return null;
	node = bare(node);
	const deeper = (/** @type {ts.Node} */ one) => readValue(one, scope, depth + 1);
	if (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) return [node.text];
	if (ts.isTemplateExpression(node)) {
		return joinAll([
			[node.head.text],
			...node.templateSpans.flatMap((span) => [
				deeper(span.expression) ?? [GAP],
				[span.literal.text]
			])
		]);
	}
	if (ts.isConditionalExpression(node)) {
		return either([deeper(node.whenTrue) ?? [GAP], deeper(node.whenFalse) ?? [GAP]]);
	}
	if (ts.isBinaryExpression(node)) return readBinary(node, deeper);
	if (ts.isCallExpression(node)) return readCall(node, scope, depth);
	return isPath(node) ? readPath(node, scope, depth) : null;
}

/**
 * @param {ts.BinaryExpression} node
 * @param {(one: ts.Node) => string[] | null} deeper
 */
function readBinary(node, deeper) {
	const op = node.operatorToken.kind;
	if (op === ts.SyntaxKind.AmpersandAmpersandToken) return deeper(node.right);
	const joined = op === ts.SyntaxKind.PlusToken;
	const alternative =
		op === ts.SyntaxKind.QuestionQuestionToken || op === ts.SyntaxKind.BarBarToken;
	if (!joined && !alternative) return null;
	const [a, b] = [deeper(node.left), deeper(node.right)];
	if (!a && !b) return null;
	return joined ? join2(a ?? [GAP], b ?? [GAP]) : either([a ?? [GAP], b ?? [GAP]]);
}

/**
 * `$derived(x)` is x; `$derived.by(fn)` and any function the source can find, its returns.
 *
 * @param {ts.CallExpression} node
 * @param {Scope} scope
 * @param {number} depth
 */
function readCall(node, scope, depth) {
	const callee = node.expression.getText();
	const first = node.arguments[0];
	if ((callee === '$derived' || callee === '$state') && first) {
		return readValue(first, scope, depth + 1);
	}
	if (callee === '$derived.by' && first) return returns(first, scope, depth);
	const fn = target(node.expression, scope, depth + 1);
	return fn && ts.isFunctionLike(fn.node) ? returns(fn.node, fn.scope, depth) : null;
}

/**
 * @param {ts.Node} node
 * @param {Scope} scope
 * @param {number} depth
 */
function readPath(node, scope, depth) {
	const found = target(/** @type {ts.Expression} */ (node), scope, depth + 1);
	const held =
		found && !ts.isFunctionLike(found.node) && !ts.isObjectLiteralExpression(found.node)
			? readValue(found.node, found.scope, depth + 1)
			: null;
	// A variable the script sets as it goes (`problem = COPY.cannotLoad`) reads each way it is set.
	const set = ts.isIdentifier(node) ? assignments(node.text, scope, depth) : [];
	return held || set.length ? either([held ?? [], ...set]) : null;
}

/** Every value the scripts assign a variable (`name = value`), each read. @type {(name: string, scope: Scope, depth: number) => string[][]} */
function assignments(name, scope, depth) {
	/** @type {string[][]} */
	const found = [];
	for (const file of scope.files) {
		/** @param {ts.Node} node */
		const visit = (node) => {
			if (
				ts.isBinaryExpression(node) &&
				node.operatorToken.kind === ts.SyntaxKind.EqualsToken &&
				ts.isIdentifier(node.left) &&
				node.left.text === name
			) {
				found.push(readValue(node.right, scope, depth + 1) ?? [GAP]);
			}
			ts.forEachChild(node, visit);
		};
		visit(file);
	}
	return found;
}

/** Every way markup can read, a block's end ending a sentence; `steady` skips what one state of a confirm's controls draws. @type {(node: any, source: string, scope: Scope, steady?: boolean) => string[]} */
function readMarkup(node, source, scope, steady = false) {
	if (!node || typeof node !== 'object') return [''];
	const inner = (/** @type {any} */ one) => readMarkup(one, source, scope, steady);
	switch (node.type) {
		case 'Text':
			return [node.data.replace(/\s+/g, ' ')];
		case 'ExpressionTag':
			return readExpression(node, source, scope);
		case 'HtmlTag':
			return [GAP];
		case 'IfBlock':
			if (steady) return [''];
			return either([inner(node.consequent), inner(node.alternate)]);
		case 'EachBlock':
		case 'AwaitBlock':
			return steady ? [''] : inner(node.body ?? node.then);
		case 'Fragment':
			return joinAll(node.nodes.map(inner));
		case 'RegularElement':
			return BLOCK_ELEMENTS.test(node.name) ? asBlock(inner(node.fragment)) : inner(node.fragment);
		case 'Component':
			return TEXT_COMPONENTS.has(node.name) ? asBlock(inner(node.fragment)) : [''];
		case 'Comment':
		case 'SnippetBlock':
			return [''];
		default:
			return inner(node.fragment ?? node.body);
	}
}

/**
 * @param {any} node
 * @param {string} source
 * @param {Scope} scope
 */
function readExpression(node, source, scope) {
	const code = source.slice(node.expression.start, node.expression.end);
	const file = sourceFile(`${scope.path}#expression`, `(${code})`);
	const statement = /** @type {ts.ExpressionStatement} */ (file.statements[0]);
	return readValue(statement.expression, scope) ?? [GAP];
}

/** The sentences of one reading, each with its word count; a block's end ends a sentence. @type {(text: string) => { words: number, gapsOnly: boolean, text: string }[]} */
export function sentencesOf(text) {
	const shape = loadVocabulary().row_shape;
	const word = new RegExp(`${shape.word}|${GAP}`, 'g');
	return text
		.split(new RegExp(`${shape.sentence_end}|${BLOCK}`))
		.map((one) => one.trim())
		.filter((one) => one.replaceAll(/[\s\p{P}]/gu, '') !== '')
		.map((one) => {
			const words = one.match(word) ?? [];
			return { words: words.length, gapsOnly: words.every((one) => one === GAP), text: one };
		});
}

/**
 * @typedef {{ line: number, component: string, kind: string, where: string, readings: string[] | null, handedIn?: string }} Message
 */

/** @param {string} one */
const allGaps = (one) => sentencesOf(one).every((s) => s.gapsOnly);

/** One message component as the screen joins it. @type {(node: any, said: any, source: string, scope: Scope) => Omit<Message, 'line'> | null} */
function messageOf(node, said, source, scope) {
	/** @type {string[][]} */
	const parts = [];
	const named = [];
	for (const prop of said.props ?? []) {
		const attribute = node.attributes.find(
			(/** @type {any} */ one) => one.type === 'Attribute' && one.name === prop
		);
		if (!attribute || attribute.value === true) continue;
		named.push(source.slice(attribute.start, attribute.end).replace(/\s+/g, ' '));
		const values = Array.isArray(attribute.value) ? attribute.value : [attribute.value];
		parts.push(joinAll(values.map((/** @type {any} */ one) => readMarkup(one, source, scope))));
	}
	const snippet = said.snippet
		? node.fragment.nodes.find(
				(/** @type {any} */ one) =>
					one.type === 'SnippetBlock' && one.expression.name === said.snippet
			)
		: null;
	if (snippet) parts.push(join2([BLOCK], readMarkup(snippet.body, source, scope, true)));
	if (said.children) {
		named.push('children');
		parts.push(readMarkup(node.fragment, source, scope));
	}
	if (!parts.length) return null;
	// A reading that is one sentence handed in whole is the other gate's, when one holds it.
	const readings = said.handedIn ? joinAll(parts).filter((one) => !allGaps(one)) : joinAll(parts);
	return {
		component: node.name,
		kind: said.kind,
		where: `${node.name} ${named.join(' ')}`.slice(0, 140),
		readings: readings.every(allGaps) ? null : readings,
		handedIn: said.handedIn
	};
}

/** Every message one component's markup shows. @type {(source: string, path: string) => Message[]} */
export function messagesIn(source, path) {
	const root = parse(source, { modern: true });
	const files = [root.instance, root.module].filter(Boolean).map((script, at) => {
		const content = /** @type {any} */ (script).content;
		return sourceFile(`${path}#${at}`, source.slice(content.start, content.end));
	});
	/** @type {Scope} */
	const scope = { path, files };
	/** @type {Message[]} */
	const found = [];
	/** @param {any} node */
	const visit = (node) => {
		if (!node || typeof node !== 'object' || node.name === 'MoreAbout') return;
		const said = node.type === 'Component' ? /** @type {any} */ (MESSAGES)[node.name] : null;
		const message = said ? messageOf(node, said, source, scope) : null;
		if (message) found.push({ line: source.slice(0, node.start).split('\n').length, ...message });
		for (const key of CHILDREN) if (node[key]) visit(node[key]);
		if (Array.isArray(node.nodes)) for (const child of node.nodes) visit(child);
	};
	visit(root.fragment);
	return found;
}

/**
 * What a message's longest reading shows: its sentences, its longest sentence, and whether a
 * whole sentence of it is a gap nobody can read.
 *
 * @param {string[]} readings
 */
export function measure(readings) {
	let sentences = 0;
	let longest = 0;
	let gapSentence = false;
	let text = '';
	for (const one of readings) {
		const each = sentencesOf(one);
		const most = Math.max(0, ...each.map((s) => s.words));
		if (each.length > sentences || (each.length === sentences && most > longest)) text = one;
		sentences = Math.max(sentences, each.length);
		longest = Math.max(longest, most);
		if (each.some((s) => s.gapsOnly)) gapSentence = true;
	}
	return {
		sentences,
		longest,
		gapSentence,
		text: text.replaceAll(BLOCK, ' ').replaceAll(GAP, '{}').replace(/\s+/g, ' ').trim()
	};
}

/**
 * What the gate makes of one message: `allowed` (named in `assembled`), `handed-in` (a failure
 * line held by the server's gate), `unread`, `over` the limits, or `ok`.
 *
 * @param {Message} message
 * @param {string} key `file  where`, as `assembled` names it
 * @param {Record<string, string>} assembled
 * @param {{ sentences: number, sentence_words: number }} limits
 */
export function verdict(message, key, assembled, limits) {
	const said = message.readings ? measure(message.readings) : null;
	if (!said && message.handedIn) return { is: 'handed-in', said };
	if (key in assembled) return { is: 'allowed', said };
	if (!said || said.gapSentence) return { is: 'unread', said };
	if (said.sentences > limits.sentences || said.longest > limits.sentence_words) {
		return { is: 'over', said };
	}
	return { is: 'ok', said };
}

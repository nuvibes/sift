// The list a string is pushed into, or the `name` it is given, where position alone says little.

import ts from 'typescript';

/** Beside one of these a `name` is a key, an icon's glyph or a component of the DESIGN GALLERY. */
const NAME_IS_A_KEY = new Set(['basis', 'filled', 'label', 'title']);

/** @param {ts.PropertyAssignment} property @param {string} name @returns {'position' | 'shape'} */
export function fieldStrength(property, name) {
	if (name !== 'name') return 'shape';
	const beside = property.parent.properties.map((one) => one.name?.getText() ?? '');
	return beside.some((one) => NAME_IS_A_KEY.has(one)) ? 'shape' : 'position';
}

/** `said` in `said.push('sent')`, or ''. @param {ts.CallExpression | ts.NewExpression} call */
export function listAddedTo(call) {
	const callee = call.expression;
	if (!ts.isPropertyAccessExpression(callee)) return '';
	if (!/^(?:push|unshift)$/.test(callee.name.text)) return '';
	return ts.isIdentifier(callee.expression) ? callee.expression.text : '';
}

/** @param {ts.Node} node @param {string} name @returns {boolean} */
function holdsName(node, name) {
	if (ts.isIdentifier(node)) return node.text === name;
	return Boolean(ts.forEachChild(node, (child) => holdsName(child, name) || undefined));
}

/** A function's own `return` of the list. @param {ts.Node} node @param {string} list @returns {ts.Node | undefined} */
function returnOf(node, list) {
	return ts.forEachChild(node, (child) => {
		if (ts.isFunctionLike(child)) return undefined;
		if (!ts.isReturnStatement(child)) return returnOf(child, list);
		return holdsName(child, list) ? child : undefined;
	});
}

/** The nearest `return` around a call that hands its list on. @param {ts.Node} call @param {string} list */
export function handedOnBy(call, list) {
	for (let at = call.parent; at && !ts.isSourceFile(at); at = at.parent) {
		const found = ts.isFunctionLike(at) ? returnOf(at, list) : undefined;
		if (found) return found;
	}
	return undefined;
}

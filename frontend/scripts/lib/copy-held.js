import ts from 'typescript';

const NAME_IS_A_KEY = new Set(['basis', 'filled', 'label', 'title']);

/** @param {ts.PropertyAssignment} property @param {string} name @returns {'position' | 'shape'} */
export function fieldStrength(property, name) {
	if (name !== 'name') return 'shape';
	const beside = property.parent.properties.map((one) => one.name?.getText() ?? '');
	return beside.some((one) => NAME_IS_A_KEY.has(one)) ? 'shape' : 'position';
}

/** @param {ts.CallExpression | ts.NewExpression} call */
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

/** @param {ts.Node} node @param {string} list @returns {ts.Node | undefined} */
function returnOf(node, list) {
	return ts.forEachChild(node, (child) => {
		if (ts.isFunctionLike(child)) return undefined;
		if (!ts.isReturnStatement(child)) return returnOf(child, list);
		return holdsName(child, list) ? child : undefined;
	});
}

/** @param {ts.Node} call @param {string} list */
export function handedOnBy(call, list) {
	for (let at = call.parent; at && !ts.isSourceFile(at); at = at.parent) {
		const found = ts.isFunctionLike(at) ? returnOf(at, list) : undefined;
		if (found) return found;
	}
	return undefined;
}

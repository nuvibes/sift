import ts from 'typescript';

const FUNCTION_WORD =
	/\b(?:the|a|an|of|to|in|is|for|and|or|on|with|this|that|it|not|from|by|your|you|be|are|was|has|have|can|will|no|any|all|at|as|its|yet|than|when|what|who|how|\w+n't)\b/i;

const PROSE_MARKS = /(?<=\w); (?=\w)| > (?=[A-Z])|`[\w.-]+`|(?<=[a-z]) # (?=[a-z])/g;

const CODE_SHAPE = /[{}<>=;\\|`$#]|\w\/\w|^\s*[-.:/]|^\s*[a-z-]+:\s*\S+;?$|\bvar\(/;

const UNIT = /\d(?:px|rem|em|ms|s|%)\b/;

const CARRIED_ON = /^\s*[.,:](?=\s+[A-Za-z])/;

const IDENTIFIER =
	/^(?![A-Za-z]+(?:\.+|:)$)[\w-]*[_./:@][\w./:@-]*$|^[a-z]+[A-Z]\w*$|^[a-z]+(?:-[a-z]+){2,}$|^[\d\W]*$/;

const LABEL_WORD = /^[A-Z][a-z]+(?:-[a-z]+)*[.\u2026]?$/;

const NAMED_THING = /^(?:an?|the|this|these|those|another|one|1) [A-Za-z][A-Za-z -]+$/;

const PLAIN_WORDS = /^\(?[a-z][a-z']*(?:,? [A-Za-z][a-z'-]*)+[.)]?$/;

const STYLE_NAME =
	/class|cls|css|style|selector|sizes|media|transition|animation|ease|font|viewbox|area|query|^d$/i;

/** @param {string} kind */
const styled = (kind) =>
	STYLE_NAME.test(kind.slice(kind.indexOf(':') + 1)) || /^(?:value|assigned):\w$/.test(kind);

const WIRE_NAME = /^(?:mode|wire|key|code|event|header|tag|cause)$|header$/i;

/** @param {string} text
 * @returns {boolean}
 */
export function sentenceShaped(text) {
	const plain = text.replace(CARRIED_ON, '').trim();
	const marked = plain.replace(PROSE_MARKS, ' ');
	const sentence = /[A-Za-z)][.!?]$/.test(plain);
	if (!/\s/.test(plain) || CODE_SHAPE.test(marked) || (!sentence && UNIT.test(marked)))
		return false;
	if (/^(?:[A-Z][a-z\s']|[A-Z]{2,} [a-z])/.test(plain)) return true;
	return FUNCTION_WORD.test(plain) && /[a-z']{2,}\s+[a-z]{2,}/i.test(plain);
}

/** @param {string} text
 */
export const hasWords = (text) => /[A-Za-z]{2,}/.test(text) && !IDENTIFIER.test(text.trim());

/** @param {string} text
 * @param {string} kind
 * @returns {boolean}
 */
export function labelShapedIn(text, kind) {
	const plain = text.trim();
	const name = kind.slice(kind.indexOf(':') + 1);
	if (LABEL_WORD.test(plain)) return !WIRE_NAME.test(name);
	if (NAMED_THING.test(plain)) return true;
	return PLAIN_WORDS.test(plain) && !styled(kind);
}

/** @param {ts.Node} node
 * @param {string} kind
 * @returns {boolean}
 */
export function templateOfWords(node, kind) {
	if (!ts.isTemplateExpression(node) || styled(kind)) return false;
	const pieces = [node.head.text, ...node.templateSpans.map((span) => span.literal.text)].map(
		(piece) => piece.replace(STYLE_UNITS, '')
	);
	const whole = pieces.join(' ').replace(CARRIED_ON, '').replace(PROSE_MARKS, ' ');
	if (CODE_SHAPE.test(whole) || /\w\($/.test(node.head.text)) return false;
	return pieces.some(
		(piece, at) =>
			(at > 0 && /^[.,:)]?\s+\(?[A-Za-z]{2,}/.test(piece)) ||
			(at < pieces.length - 1 && /(?:^|[\s(])[A-Za-z]+\s+$/.test(piece))
	);
}

const STYLE_UNITS = /(?<![A-Za-z])(?:px|rem|em|deg|fr|vh|vw)(?![A-Za-z])/g;

const ONE_OR_MANY = /(?:[!=]==|[<>]=?)\s*1\b|\b(?:single|one)\b/;

/** @param {ts.Node} literal
 * @param {string} text
 * @returns {boolean}
 */
export function pluralForm(literal, text) {
	let child = literal;
	let at = literal.parent;
	while (at && ts.isParenthesizedExpression(at)) {
		child = at;
		at = at.parent;
	}
	return Boolean(
		at &&
		ts.isConditionalExpression(at) &&
		child !== at.condition &&
		ONE_OR_MANY.test(at.condition.getText()) &&
		/^[A-Za-z0-9' ]+$/.test(text) &&
		!/^(?:on|off)$/.test(text)
	);
}

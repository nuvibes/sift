// What a string looks like when its position says nothing about it: words for a person, or code.
// `copy.js` finds the strings and asks here.

import ts from 'typescript';

/** Everyday words a sentence has and a list of class names does not. */
const FUNCTION_WORD =
	/\b(?:the|a|an|of|to|in|is|for|and|or|on|with|this|that|it|not|from|by|your|you|be|are|was|has|have|can|will|no|any|all|at|as|its|yet|than|when|what|who|how|\w+n't)\b/i;

/** Prose that looks like code: a semicolon between words, a breadcrumb's spaced `>`, a `name`, a
 * mark named between words ("a color as # and six digits"). */
const PROSE_MARKS = /(?<=\w); (?=\w)| > (?=[A-Z])|`[\w.-]+`|(?<=[a-z]) # (?=[a-z])/g;

/** Characters prose does not use and code does. */
const CODE_SHAPE = /[{}<>=;\\|`$#]|\w\/\w|^\s*[-.:/]|^\s*[a-z-]+:\s*\S+;?$|\bvar\(/;

/** A length or a time: code in a style, a measurement in a sentence. */
const UNIT = /\d(?:px|rem|em|ms|s|%)\b/;

/** Punctuation that carries on from the piece before: ". The file stays in its folder." */
const CARRIED_ON = /^\s*[.,:](?=\s+[A-Za-z])/;

/**
 * A literal that only names something: a key, a path, a wire value, a camelCase name, a dashed code
 * (`no-fresh-password`). One word of plain letters is NOT this (`label: 'Faces'` is copy), and
 * neither is a hyphenated word, nor a word trailing full stops or a colon: "Saving..." and
 * "Cancel:" are words, not dotted names.
 */
const IDENTIFIER =
	/^(?![A-Za-z]+(?:\.+|:)$)[\w-]*[_./:@][\w./:@-]*$|^[a-z]+[A-Z]\w*$|^[a-z]+(?:-[a-z]+){2,}$|^[\d\W]*$/;

/** One word written as a label: "Faces", "Auto-enrich", "Reading\u2026". */
const LABEL_WORD = /^[A-Z][a-z]+(?:-[a-z]+)*[.\u2026]?$/;

/** A noun with its article or its one: "a stash-box", "these tags", "1 small group". */
const NAMED_THING = /^(?:an?|the|this|these|those|another|one|1) [A-Za-z][A-Za-z -]+$/;

/** Lower-case words and nothing else, which a list of class names is too: see `STYLE_NAME`. */
const PLAIN_WORDS = /^\(?[a-z][a-z']*(?:,? [A-Za-z][a-z'-]*)+[.)]?$/;

/** A name that holds classes, selectors or a drawing's numbers, never words. */
const STYLE_NAME =
	/class|cls|css|style|selector|sizes|media|transition|animation|ease|font|viewbox|area|query|^d$/i;

/** Whether what holds a string is a style's name, or a variable of one letter, which says nothing. @param {string} kind */
const styled = (kind) =>
	STYLE_NAME.test(kind.slice(kind.indexOf(':') + 1)) || /^(?:value|assigned):\w$/.test(kind);

/** A name whose one capital word is a stored value rather than a label. */
const WIRE_NAME = /^(?:mode|wire|key|code|event|header|tag|cause)$|header$/i;

/**
 * Whether a string, found in a position that says nothing, reads as words for a person.
 *
 * @param {string} text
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

/**
 * Whether a string found in a copy position carries any words at all.
 *
 * @param {string} text
 */
export const hasWords = (text) => /[A-Za-z]{2,}/.test(text) && !IDENTIFIER.test(text.trim());

/**
 * Whether a string too short to be a sentence is still words, told by its shape and by the name it
 * is held under (`table:people`, `value:said`, `attribute:plural`).
 *
 * @param {string} text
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

/**
 * Whether a template puts a word beside a value with a space between, as a sentence does and a
 * path, a class or a style does not: `${n} files`, `New ${noun}`.
 *
 * @param {ts.Node} node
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

/** Units a style is written in, which a template puts beside a number as it does a word. */
const STYLE_UNITS = /(?<![A-Za-z])(?:px|rem|em|deg|fr|vh|vw)(?![A-Za-z])/g;

/** A question about one or many, whose answers are a word's two forms. */
const ONE_OR_MANY = /(?:[!=]==|[<>]=?)\s*1\b|\b(?:single|one)\b/;

/**
 * Whether a literal is one form of a word chosen by a count: `n === 1 ? 'file' : 'files'`.
 *
 * @param {ts.Node} literal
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

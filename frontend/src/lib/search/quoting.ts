// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * How one filter's values are written into a query and read back out of one: the quoting rule the
 * server's parser holds, and the only copy of it in the client.
 */

/* A value written so the parser reads it back as the same value.
 *
 * Quoted when it contains whitespace, a comma, a pipe or a quote, which would otherwise end the
 * value, or begins with a minus, which would otherwise refuse it. Inside the quotes a quote is
 * doubled, the language's one escape: `tags:"say ""hi"""` is the tag `say "hi"`.
 */
export function quoted(value: string): string {
	return /^-|[\s,"|]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

/** A value as a named parameter holds it: quoted where a separator, a quote or a minus would
 * misread it. */
export function parameterValue(value: string): string {
	return /^-|[|,"]/.test(value) ? quoted(value) : value;
}

/**
 * The values in one filter's value text, and whether a pipe joined them (any) rather than a comma
 * (all). Quote-aware as the server's splitter is: inside quotes a pipe, a comma or a leading minus
 * belongs to the value, a doubled quote is one quote, and the quoting itself is dropped.
 */
export function valuesIn(body: string): { values: string[]; any: boolean; every: boolean } {
	const values: string[] = [];
	let current = '';
	let inside = false;
	let any = false;
	// A comma was written, even after a single value: `a,` is an all-of list of one.
	let every = false;
	for (let at = 0; at < body.length; at += 1) {
		const character = body[at];
		if (character === '"' && inside && body[at + 1] === '"') {
			current += '"';
			at += 1;
		} else if (character === '"') inside = !inside;
		else if (!inside && (character === '|' || character === ',')) {
			any ||= character === '|';
			every ||= character === ',';
			values.push(current);
			current = '';
		} else current += character;
	}
	values.push(current);
	return { values: values.map((one) => one.trim()).filter(Boolean), any, every: every && !any };
}

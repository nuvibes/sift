// SPDX-License-Identifier: AGPL-3.0-or-later

export function quoted(value: string): string {
	return /^-|[\s,"|]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

export function parameterValue(value: string): string {
	return /^-|[|,"]/.test(value) ? quoted(value) : value;
}

export function valuesIn(body: string): { values: string[]; any: boolean; every: boolean } {
	const values: string[] = [];
	let current = '';
	let inside = false;
	let any = false;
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

// SPDX-License-Identifier: AGPL-3.0-or-later

import { parameterValue, valuesIn } from '$lib/search/quoting';
import { FIELDS, parseQuery, type ParsedClause } from '$lib/search/search.svelte';

export interface Named {
	excluded: boolean;
	all: boolean;
	values: string[];
}

export interface Part extends Named {
	field: string;
}

export function taken(value: string): Named {
	const excluded = value.startsWith('-') && value.length > 1;
	const { values, any, every } = valuesIn(excluded ? value.slice(1) : value);
	return { excluded, all: !any && (values.length > 1 || every), values };
}

export function written(held: Named): string {
	const values = held.values.map(parameterValue);
	const alone = held.all && !held.excluded && values.length === 1 ? ',' : '';
	return `${held.excluded ? '-' : ''}${values.join(held.all ? ',' : '|')}${alone}`;
}

export function partsOf(query: string, names: readonly string[] = FIELDS): Part[] {
	const out: Part[] = [];
	for (const [field, value] of new URLSearchParams(query)) {
		if (field === 'q') continue;
		if (!names.includes(field)) continue;
		const held = taken(value);
		if (held.values.length > 0) out.push({ field, ...held });
	}
	return out;
}

export function sameFilters(one: Part[], other: Part[]): boolean {
	if (one.length !== other.length) return false;
	const spelled = (parts: Part[]) => parts.map((part) => `${part.field}=${written(part)}`).sort();
	const [here, there] = [spelled(one), spelled(other)];
	return here.every((each, at) => each === there[at]);
}

function asParameter(clause: ParsedClause): [string, string] | null {
	const field = clause.field;
	if (field === null || field === undefined) return null;
	if (!(FIELDS as readonly string[]).includes(field)) return null;
	if (clause.present !== null && clause.present !== undefined) return null;
	if (clause.values.length === 0) return null;
	if (clause.values.some((one) => /["|,]/.test(one))) return null;
	return [
		field,
		written({
			excluded: clause.negated,
			all: clause.match !== 'any' && clause.values.length > 1,
			values: clause.values
		})
	];
}

export async function asNamedFilters(query: string): Promise<string> {
	const params = new URLSearchParams(query);
	const typed = params.get('q') ?? '';
	if (!typed.trim()) return query;

	const parsed = await parseQuery(typed);
	const left: string[] = [];
	const moved: [string, string][] = [];
	for (const clause of parsed.clauses) {
		const named = asParameter(clause);
		const held = named !== null && (params.has(named[0]) || moved.some(([f]) => f === named[0]));
		if (named === null || held) left.push(clause.query);
		else moved.push(named);
	}
	if (moved.length === 0) return query;

	const rest = [...left, parsed.text].filter(Boolean).join(' ').trim();
	if (rest) params.set('q', rest);
	else params.delete('q');
	for (const [field, value] of moved) params.set(field, value);
	return params.toString();
}

export function typedParts(typed: string, fields: readonly string[]): Part[] {
	const out: Part[] = [];
	const tokens = typed.match(/(?:[^\s"]+|"[^"]*")+/g) ?? [];
	for (const token of tokens) {
		const at = token.indexOf(':');
		if (at <= 0) continue;
		const excluded = token.startsWith('-');
		const field = token.slice(excluded ? 1 : 0, at);
		if (!fields.includes(field)) continue;
		const value = token.slice(at + 1);
		const signed = value.startsWith('-') && value.length > 1;
		const { values, any } = valuesIn(signed ? value.slice(1) : value);
		if (values.length === 0) continue;
		const held: Named = { excluded: excluded || signed, all: !any && values.length > 1, values };
		const already = out.find((one) => one.field === field && one.excluded === held.excluded);
		if (already) already.values.push(...held.values);
		else out.push({ field, ...held });
	}
	return out;
}

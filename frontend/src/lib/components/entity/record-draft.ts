/* SPDX-License-Identifier: AGPL-3.0-or-later */

import { fields, type RecordSubject } from '$lib/entity/records.svelte';

const APART: Partial<Record<RecordSubject, readonly string[]>> = {
	person: ['name', 'details', 'aliases', 'links', 'tags', 'accounts', 'sources', 'age']
};

export function recordFrom(
	subject: RecordSubject,
	draft: Record<string, unknown>
): Record<string, unknown> {
	const elsewhere = APART[subject] ?? [];
	const out: Record<string, unknown> = {};
	for (const one of fields.of(subject)) {
		if (elsewhere.includes(one.key)) continue;
		out[one.key] = draft[one.key] ?? null;
	}
	return out;
}

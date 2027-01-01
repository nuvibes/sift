// SPDX-License-Identifier: AGPL-3.0-or-later

const DEPTH = 'depth';
const DIRECT = 'direct';

export function directContents(query: Record<string, string>): Record<string, string> {
	if ((query.q ?? '').trim() !== '') return query;
	return { ...query, [DEPTH]: DIRECT };
}

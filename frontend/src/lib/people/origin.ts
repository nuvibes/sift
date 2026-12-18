// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * Where a name on a file came from, when a pass put it there rather than a person or a face on the
 * file: the words and the glyph the Enriched by column already says each origin with.
 */
import type { IconName } from '$lib/design/icons';
import { boxRowLabel, facetValueIcon, facetValueLabel } from '$lib/components/shell/facet-labels';

export interface NameOrigin {
	label: string;
	icon: IconName;
}

/** What the server says of one person on one file (`PersonView.source`, `.source_name`). */
interface OriginOf {
	source?: string | null;
	source_name?: string | null;
}

/* The asset tables' word for a box's filing, against the column's `stash`. */
const BOX = 'stash_box';

/** The origin of a name a pass put on a file, or null for one a person or a face put there. */
export function nameOrigin(person: OriginOf): NameOrigin | null {
	const source = person.source;
	if (!source) return null;
	if (source === BOX) {
		return {
			label: person.source_name
				? boxRowLabel(person.source_name)
				: facetValueLabel('enriched', 'stash'),
			icon: facetValueIcon('enriched', 'stash') ?? 'auto_fix_high'
		};
	}
	if (source === 'username') {
		return {
			label: person.source_name
				? `Sift: from the Username ${person.source_name}`
				: 'Sift: from a Username',
			icon: 'alternate_email'
		};
	}
	const said = facetValueLabel('enriched', source);
	return {
		label: said === source ? 'Sift: from a task over the library' : said,
		icon: facetValueIcon('enriched', source) ?? 'auto_fix_high'
	};
}

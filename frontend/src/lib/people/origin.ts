// SPDX-License-Identifier: AGPL-3.0-or-later
import type { IconName } from '$lib/design/icons';
import { boxRowLabel, facetValueIcon, facetValueLabel } from '$lib/components/shell/facet-labels';

export interface NameOrigin {
	label: string;
	icon: IconName;
}

interface OriginOf {
	source?: string | null;
	source_name?: string | null;
}

const BOX = 'stash_box';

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
		label: said === source ? 'Sift: from a library task' : said,
		icon: facetValueIcon('enriched', source) ?? 'auto_fix_high'
	};
}

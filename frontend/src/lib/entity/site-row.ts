import { pickRow, type Drawable } from '$lib/entity/entity-picture';
import type { PickChoice } from '$lib/components/common/verbs';

export function siteRow(site: Drawable): PickChoice {
	return pickRow('site', site);
}

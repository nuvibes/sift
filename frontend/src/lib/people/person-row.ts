import { pickRow, type Drawable } from '$lib/entity/entity-picture';
import type { PickChoice } from '$lib/components/common/verbs';

export function personRow(person: Drawable): PickChoice {
	return pickRow('person', person);
}

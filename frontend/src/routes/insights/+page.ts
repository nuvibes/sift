import { placeOf, type Place } from '$lib/components/insights/period';

export function load({ url }: { url: URL }): Place {
	return placeOf(url);
}

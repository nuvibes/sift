/* The tags wall as one list grouped by category, read as a page of it: the server has no such order,
 * but it lists one category at a time and says how many each holds, so a page is taken out of the
 * categories it falls in. */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { facetValueLabel } from '$lib/components/shell/facet-labels';
import { asked, type PageAsk } from '$lib/grid/anchor';
import type { Tag } from '$lib/entity/tags.svelte';

type Facets = components['schemas']['FacetCounts'];
type List = components['schemas']['TagList'];

/** A tag as the wall lists it, with the category it stands under where the wall is grouped. */
export type ListedTag = Tag & { category_group?: string };

/** The most categories the server names in one answer; tags past them stand under none. */
const MOST_CATEGORIES = 200;

export const NO_CATEGORY = 'No category';

/** Said as a name whatever it holds: a leading minus would refuse it. */
const named = (value: string) => `"${value}"`;

export async function pageByCategory(
	question: Record<string, string | string[]>,
	page: PageAsk
): Promise<{ items: ListedTag[]; total: number; offset: number }> {
	const { sort: _sort, ...filters } = question;
	const [facets, all] = await Promise.all([
		api.get<Facets>('/tags/facets', {
			query: { ...filters, facet: 'category', limit: MOST_CATEGORIES }
		}),
		api.get<List>('/tags', { query: { ...question, limit: 1, offset: 0 } })
	]);
	/* A row's place among the groups is not one the server can say, so an address's row opens at the
	   place it had. */
	const offset = 'from' in page ? (page.near ?? 0) : page.offset;
	const categories = facets.values
		.filter((one) => one.count > 0)
		.map((one) => ({
			value: one.value,
			label: facetValueLabel('category', one.value),
			count: one.count
		}))
		.sort((one, other) => one.label.localeCompare(other.label));
	if (categories.length === 0) {
		const plain = await api.get<List>('/tags', {
			query: { ...question, ...asked({ limit: page.limit, offset }) }
		});
		return { items: plain.items, total: plain.total, offset: plain.offset };
	}
	const within = categories.reduce((sum, one) => sum + one.count, 0);
	const groups = [
		...categories.map((one) => ({ ...one, category: [named(one.value)] })),
		{
			label: NO_CATEGORY,
			count: Math.max(0, all.total - within),
			category: categories.map((one) => `-${named(one.value)}`)
		}
	];
	let start = 0;
	const reads: Promise<ListedTag[]>[] = [];
	for (const { label, count, category } of groups) {
		const from = Math.max(0, offset - start);
		const limit = Math.min(count, offset + page.limit - start) - from;
		start += count;
		if (limit <= 0) continue;
		reads.push(
			api
				.get<List>('/tags', { query: { ...question, category, limit, offset: from } })
				.then((answer) => answer.items.map((tag) => ({ ...tag, category_group: label })))
		);
	}
	return { items: (await Promise.all(reads)).flat(), total: all.total, offset };
}

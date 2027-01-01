<script lang="ts">
	/* DRESSED BY: KeptPill (the pill, the bubble, the three dots and the right-click are all its: */

	import KeptPill from '$lib/components/common/KeptPill.svelte';
	import FilterChip from './FilterChip.svelte';
	import { partsOf } from '$lib/search/query-parts';
	import type { Verb } from '$lib/components/common/verbs';
	import type { SavedSearch } from '$lib/search/saved-searches.svelte';

	interface Props {
		kept: SavedSearch;
		onapply: (kept: SavedSearch) => void;
		onupdate?: (kept: SavedSearch) => void;
		onedit?: (kept: SavedSearch) => void;
		onrename?: (kept: SavedSearch) => void;
		onremove?: (kept: SavedSearch) => void;
		onopenwith?: (kept: SavedSearch) => void;
		opens?: boolean;
		applied?: boolean;
		busy?: boolean;
	}

	let {
		kept,
		onapply,
		onupdate,
		onedit,
		onrename,
		onremove,
		onopenwith,
		opens = false,
		applied = false,
		busy = false
	}: Props = $props();

	const parts = $derived(partsOf(kept.query));

	const onAUsername = $derived(new URLSearchParams(kept.query).has('username'));

	const verbs = $derived.by(() => {
		const rows: Verb[] = [];
		if (onedit) {
			rows.push({
				id: 'edit',
				label: 'Edit',
				icon: 'edit',
				group: 'change',
				singleOnly: true,
				run: () => onedit(kept)
			});
		}
		if (onrename) {
			rows.push({
				id: 'rename',
				label: 'Rename',
				icon: 'edit_square',
				group: 'change',
				singleOnly: true,
				run: () => onrename(kept)
			});
		}
		if (onupdate) {
			rows.push({
				id: 'update',
				label: 'Update from current filters',
				icon: 'sync',
				group: 'change',
				singleOnly: true,
				run: () => onupdate(kept)
			});
		}
		if (onopenwith) {
			rows.push({
				id: 'opens-with',
				label: opens ? "Don't open this page with this filter" : 'Open this page with this filter',
				icon: 'flag',
				filled: opens,
				group: 'keep',
				singleOnly: true,
				run: () => onopenwith(kept)
			});
		}
		if (onremove) {
			rows.push({
				id: 'remove',
				label: 'Delete',
				icon: 'delete',
				destructive: true,
				singleOnly: true,
				run: () => onremove(kept)
			});
		}
		return rows;
	});
</script>

<KeptPill
	id={kept.id}
	name={kept.name}
	icon="filter_alt"
	{verbs}
	{applied}
	{busy}
	onapply={() => onapply(kept)}
	holds={parts.length > 0 || onAUsername ? chips : undefined}
	nothing="Everything"
/>

{#snippet chips()}
	{#if onAUsername}
		<FilterChip field="username" values={['one username']} />
	{/if}
	{#each parts as part, at (at)}
		{#each part.values as one, nth (nth)}
			<FilterChip
				field={part.field}
				values={[one]}
				of={part.values.length}
				all={part.all}
				excluded={part.excluded}
				matchShown
			/>
		{/each}
	{/each}
{/snippet}

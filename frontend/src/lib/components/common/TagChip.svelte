<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'TagChip',
		category: 'primitive',
		role: 'a tag drawn as a chip',
		basis: 'composes:Chip',
		states: ['default', 'removable']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a tag drawn as a Chip, which it composes. */
	import Chip from '$lib/components/common/Chip.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import SharingMark from '$lib/components/common/SharingMark.svelte';

	interface Props {
		name: string;
		count?: number | null;
		onselect?: () => void;
		onremove?: () => void;
		dropping?: boolean;
		selected?: boolean;
		shared?: boolean;
		restricted?: boolean;
		hidden?: boolean;
		onsharing?: () => void;
	}

	let {
		name,
		count = null,
		onselect,
		onremove,
		dropping = false,
		selected = false,
		shared = false,
		restricted = false,
		hidden = false,
		onsharing
	}: Props = $props();

	const marked = $derived(shared || restricted || hidden);
</script>

<Chip
	{onselect}
	{onremove}
	{dropping}
	{selected}
	removeLabel="Remove {name}"
	shape="pill"
	size="sm"
>
	{#snippet lead()}
		<span class="hash" aria-hidden="true">#</span>
	{/snippet}

	{name}

	{#snippet trail()}
		{#if count !== null}<span class="count">{counted(count)}</span>{/if}
	{/snippet}

	{#snippet aside()}
		{#if marked}
			<SharingMark what="Tag" {shared} {restricted} {hidden} onopen={onsharing} />
		{/if}
	{/snippet}
</Chip>

<style>
	.hash {
		flex: none;
		color: var(--sift-ink-3);
	}

	.count {
		color: var(--sift-ink-3);
		font-variant-numeric: tabular-nums;
	}
</style>

<script lang="ts">
	/* One guest or one group on a phone's sharing sheet: the name, and one of three answers. What
	 * reaches a guest from elsewhere stands under it, handed in by the panel. */
	import type { Snippet } from 'svelte';
	import Segments, { type Segment } from '$lib/components/common/Segments.svelte';
	import type { Reading, Standing } from '$lib/library/sharing';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		name: string;
		/** Under the name, quieter: how many guests a group holds, or the outcome from elsewhere. */
		aside?: string;
		/** What is set here; `mixed` lights none of the three. */
		value: Reading;
		/** What it comes to, where something from elsewhere decides it instead. */
		outcome?: Reading;
		saving: boolean;
		onchoose: (standing: Standing) => void;
		children?: Snippet;
	}

	let { name, aside, value, outcome = value, saving, onchoose, children }: Props = $props();

	const ANSWERS: readonly Segment[] = [
		{ value: 'private', label: 'Not shared' },
		{ value: 'shared', label: 'Shared', tone: 'yes' },
		{ value: 'restricted', label: 'Restricted', tone: 'no' }
	];
</script>

<li class="row">
	<span class="who">
		<span class="name">{name}</span>
		{#if aside}<span class="aside">{aside}</span>{/if}
	</span>
	<Segments
		segments={ANSWERS}
		{value}
		inForce={outcome}
		label="Sharing for {name}"
		disabled={momentary(saving)}
		onchange={(next) => onchoose(next as Standing)}
	/>
	{@render children?.()}
</li>

<style>
	.row {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-1) var(--space-3);
		padding-block: var(--space-1);
	}

	/* The same room on every row, so all the answers sit beside the names or all under them. */
	.who {
		display: flex;
		flex: 1 1 5rem;
		flex-direction: column;
		min-inline-size: 0;
	}

	.name {
		font: var(--text-label);
		color: var(--sift-ink);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.aside {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>

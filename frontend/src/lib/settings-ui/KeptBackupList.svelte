<script lang="ts">
	/* Automatic backups, a first few at a time: each by its day and size, and where it is kept, the
	   word for why. */
	import { FirstFew, LabelledRow, ShowMore } from '$lib/components/common';
	import { size } from '$lib/library/facts';
	import { onRecord } from '$lib/shell/when';
	import { COPY } from './Backup.search';
	import type { KeptBackup } from './backup-state.svelte';

	interface Props {
		backups: KeptBackup[];
		/** What the list is, for a reader: the heading or sentence over it. */
		label: string;
	}

	let { backups, label }: Props = $props();

	const steps = new FirstFew(() => backups.length);
</script>

<ul class="days" aria-label={label}>
	{#each steps.of(backups) as one (one.name)}
		<li>
			<LabelledRow label={onRecord(one.taken_at)} help={size(one.size_bytes) ?? ''}>
				{#if one.reason}
					<span class="reason">{COPY.kept.reasons[one.reason] ?? ''}</span>
				{/if}
			</LabelledRow>
		</li>
	{/each}
</ul>
<ShowMore of={steps} noun={COPY.kept.noun} />

<style>
	.days {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.reason {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
</style>

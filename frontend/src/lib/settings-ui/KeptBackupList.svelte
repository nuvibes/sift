<script lang="ts">
	/* Automatic backups, a first few at a time: each by its day and size, and where it is kept, the
	   word for why. */
	import { Button, LabelledRow } from '$lib/components/common';
	import { FIRST_FEW } from '$lib/components/common/first-few';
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

	let shown = $state(FIRST_FEW);
	const hidden = $derived(Math.max(0, backups.length - shown));
	const step = $derived(Math.min(FIRST_FEW, hidden));
</script>

<ul class="days" aria-label={label}>
	{#each backups.slice(0, shown) as one (one.name)}
		<li>
			<LabelledRow label={onRecord(one.taken_at)} help={size(one.size_bytes) ?? ''}>
				{#if one.reason}
					<span class="reason">{COPY.kept.reasons[one.reason] ?? ''}</span>
				{/if}
			</LabelledRow>
		</li>
	{/each}
</ul>
{#if hidden > 0 || shown > FIRST_FEW}
	<div class="more">
		{#if hidden > 0}
			<Button tone="secondary" size="small" onclick={() => (shown += FIRST_FEW)}>
				{COPY.kept.more(step)}
			</Button>
		{/if}
		{#if shown > FIRST_FEW}
			<Button tone="secondary" size="small" onclick={() => (shown = FIRST_FEW)}>
				{COPY.kept.fewer}
			</Button>
		{/if}
	</div>
{/if}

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

	.more {
		display: flex;
		gap: var(--space-2);
		padding: var(--space-2) 0 var(--space-3);
	}
</style>

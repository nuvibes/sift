<script lang="ts">
	interface Entry {
		id: string;
		label: string;
		note?: string;
		paint: string;
	}

	interface Props {
		label: string;
		entries: readonly Entry[];
		current?: string | null;
	}

	let { label, entries, current = null }: Props = $props();
</script>

<nav class="section-index" aria-label={label}>
	<ol>
		{#each entries as entry (entry.id)}
			<li>
				<a href={`#${entry.id}`} aria-current={entry.id === current ? 'location' : undefined}>
					<span class="mark" aria-hidden="true" style:background-color={entry.paint}></span>
					<span class="label">{entry.label}</span>
					{#if entry.note}<span class="note">{entry.note}</span>{/if}
				</a>
			</li>
		{/each}
	</ol>
</nav>

<style>
	.section-index {
		position: sticky;
		inset-block-start: 0;
		align-self: start;
	}

	ol {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	a {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		column-gap: var(--space-3);
		align-items: center;
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-md);
		color: var(--sift-ink-2);
		font: var(--text-body);
		text-decoration: none;
		transition:
			color var(--dur-instant) var(--ease),
			background var(--dur-instant) var(--ease);
	}

	a:hover,
	a[aria-current] {
		background: var(--sift-surface-3);
		color: var(--sift-ink);
	}

	a:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	:global(:root[data-motion='reduce']) a {
		transition: none;
	}

	.mark {
		grid-row: span 2;
		inline-size: var(--chart-key-mark);
		block-size: var(--chart-key-mark);
		border-radius: var(--radius-full);
	}

	.label {
		white-space: nowrap;
	}

	.note {
		grid-column: 2;
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.section-index {
			position: static;
		}

		ol {
			flex-direction: row;
			flex-wrap: wrap;
		}

		a {
			min-block-size: var(--touch-target);
		}

		.note {
			display: none;
		}
	}
</style>

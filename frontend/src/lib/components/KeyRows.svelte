<script lang="ts">
	import type { Shortcut } from '$lib/shell/shortcuts';

	interface Props {
		shortcuts: readonly Shortcut[];
		widest?: readonly string[];
	}

	let { shortcuts, widest = [] }: Props = $props();
</script>

<dl>
	{#each shortcuts as row, at (row.id)}
		<dt>
			{row.shown}{#if at === 0 && widest.length > 0}<span class="sizer" aria-hidden="true">
					{#each widest as key, which (`${which}:${key}`)}<span>{key}</span>{/each}
				</span>{/if}
		</dt>
		<dd>{row.does}</dd>
	{/each}
</dl>

<style>
	dl {
		display: grid;
		grid-template-columns: auto 1fr;
		align-items: baseline;
		gap: var(--space-2) var(--space-4);
		margin: 0;
	}

	.sizer {
		display: block;
		block-size: 0;
		overflow: hidden;
		visibility: hidden;
	}

	.sizer > span {
		display: block;
	}

	dt {
		color: var(--sift-ink);
		font: var(--text-data);
		white-space: nowrap;
	}

	dd {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}
</style>

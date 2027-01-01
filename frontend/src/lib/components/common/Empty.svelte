<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Empty',
		category: 'composition',
		role: 'what a screen says when it has nothing to show: a glyph, a sentence, maybe an act',
		basis: 'own',
		states: ['a page, with its one act', 'a block inside a page', 'busy']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing to behave. */

	import type { Snippet } from 'svelte';

	import Icon from '$lib/components/Icon.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import type { IconName } from '$lib/design/icons';

	import { centred } from './centred';

	interface Props {
		children: Snippet;
		icon?: IconName;
		title?: string;
		action?: Snippet;
		note?: Snippet;
		scope?: 'page' | 'block';
		quiet?: boolean;
		busy?: boolean;
	}

	let {
		children,
		icon = 'inbox',
		title,
		action,
		note,
		scope,
		quiet = false,
		busy = false
	}: Props = $props();

	const block = $derived((scope ?? (quiet ? 'block' : 'page')) === 'block');
</script>

<div
	class="empty"
	class:block
	role="status"
	aria-busy={busy || undefined}
	{@attach block ? null : centred}
>
	{#if !block}
		<span class="glyph" aria-hidden="true">
			{#if busy}<Spinner size={20} />{:else}<Icon name={icon} size={28} />{/if}
		</span>
	{/if}

	{#if title && !block}<p class="title">{title}</p>{/if}

	<p class="said">
		{#if busy && block}<Spinner size={16} />{/if}
		{@render children()}
	</p>

	{#if action}<div class="act">{@render action()}</div>{/if}
	{#if note}<p class="said note">{@render note()}</p>{/if}
</div>

<style>
	.empty {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-8) var(--space-4);
		text-align: center;
	}

	.empty:not(.block) {
		box-sizing: border-box;
		justify-content: center;
		min-block-size: var(--empty-room, 0);
		padding-block-end: var(--empty-foot, var(--space-8));
	}

	.glyph {
		display: grid;
		place-items: center;
		inline-size: 56px;
		block-size: 56px;
		border-radius: var(--radius-full);
		background: var(--sift-surface-2);
		color: var(--sift-ink-3);
	}

	.title {
		margin: var(--space-1) 0 0;
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
		color: var(--sift-ink);
	}

	.said {
		margin: 0;
		max-inline-size: 46ch;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.said :global(.spinner) {
		margin-inline-end: var(--space-2);
	}

	.act {
		margin-block-start: var(--space-2);
	}

	.note {
		margin-block-start: var(--space-2);
	}

	.block {
		align-items: flex-start;
		padding: 0;
		text-align: start;
	}

	.block .act {
		margin-block-start: var(--space-1);
	}
</style>

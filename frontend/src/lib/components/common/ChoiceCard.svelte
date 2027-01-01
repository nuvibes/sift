<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ChoiceCard',
		category: 'control',
		role: 'one of a few large choices that are picked like radio buttons, drawn as a card',
		basis: 'bits-ui:RadioGroup',
		states: ['resting', 'chosen', 'disabled']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { RadioGroup } from 'bits-ui';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		name: string;
		icon?: IconName;
		iconFilled?: boolean;
		note?: string;
		aside?: string;
		footnote?: string;
		value?: string;
		chosen?: boolean;
		preview?: Snippet;
		onchoose?: () => void;
		role?: 'radio' | 'button';
		dense?: boolean;
	}

	let {
		name,
		icon,
		iconFilled = false,
		note,
		aside,
		footnote,
		value = '',
		chosen = false,
		preview,
		onchoose,
		role = 'radio',
		dense = false
	}: Props = $props();
</script>

{#snippet inside()}
	{#if preview}<span class="preview">{@render preview()}</span>{/if}
	<span class="name">
		{#if icon}<Icon name={icon} filled={iconFilled} size={16} />{/if}
		{name}
		{#if aside}<span class="aside">{aside}</span>{/if}
	</span>
	{#if note}<span class="note">{note}</span>{/if}
	{#if footnote}<span class="footnote">{footnote}</span>{/if}
{/snippet}

{#if role === 'radio'}
	<RadioGroup.Item {value}>
		{#snippet child({ props })}
			<button {...props} class="card" class:dense>
				{@render inside()}
			</button>
		{/snippet}
	</RadioGroup.Item>
{:else}
	<button type="button" class="card" class:dense aria-pressed={chosen} onclick={onchoose}>
		{@render inside()}
	</button>
{/if}

<style>
	.card {
		display: grid;
		align-content: start;
		gap: var(--space-1);
		color: var(--sift-ink-2);
		padding: var(--choice-pad, var(--space-3));
		border: 1px solid transparent;
		border-radius: var(--radius-md);
		background: var(--sift-card);
		text-align: start;
		min-inline-size: 0;
		overflow-wrap: anywhere;
		cursor: pointer;
		transition:
			border-color var(--dur-instant) var(--ease),
			background var(--dur-instant) var(--ease);
	}

	@media (hover: hover) {
		.card:hover {
			border-color: var(--sift-ink-3);
		}
	}

	.card[aria-checked='true'],
	.card[aria-pressed='true'] {
		border-color: var(--sift-accent-text);
		background: var(--sift-accent-bg);
	}

	.card.dense {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-2) var(--space-3);
		border-color: var(--sift-line);
		background: var(--sift-surface-1);
		color: var(--sift-ink-2);
	}

	@media (hover: hover) {
		.card.dense:hover {
			border-color: var(--sift-line);
			background: var(--sift-surface-3);
			color: var(--sift-ink);
		}
	}

	.card.dense[aria-checked='true'],
	.card.dense[aria-pressed='true'] {
		border-color: var(--sift-ink-3);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
	}

	.card.dense .preview {
		margin-block-end: 0;
	}

	.card.dense .name {
		font: var(--text-body);
		color: inherit;
		white-space: nowrap;
	}

	.card:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.preview {
		display: block;
		margin-block-end: var(--space-2);
	}

	.name {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		font: var(--text-label);
		color: var(--sift-ink);
	}

	.aside {
		color: var(--sift-ink-3);
		font-weight: 400;
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.footnote {
		margin-block-start: var(--space-1);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	:global(:root[data-motion='reduce']) .card {
		transition: none;
	}
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.card {
			min-block-size: var(--touch-target);
		}
	}
</style>

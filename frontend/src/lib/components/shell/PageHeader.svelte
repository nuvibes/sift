<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { counted, withSize } from '$lib/entity/entity-counts';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		title: string;
		icon?: IconName;
		level?: 1 | 2;
		count?: number;
		bytes?: number | null;
		beside?: Snippet;
		titleHidden?: boolean;
		status?: Snippet;
		controls?: Snippet;
		lede?: Snippet;
		inset?: boolean;
		lettered?: boolean;
	}

	let {
		title,
		icon,
		level = 1,
		count,
		bytes = null,
		beside,
		titleHidden = false,
		status,
		controls,
		lede,
		inset = false,
		lettered = false
	}: Props = $props();
</script>

<header class="page-header" class:inset class:lettered>
	<div class="row" class:tabbed={titleHidden}>
		{#if level === 2}
			<h2 class:unseen={titleHidden}>{title}</h2>
		{:else}
			<h1 class:unseen={titleHidden}>
				{#if icon}<Icon name={icon} size={20} />{/if}
				{title}
			</h1>
		{/if}

		{@render beside?.()}

		{#if count !== undefined && count > 0 && !titleHidden}
			<span class="count">{withSize(counted(count), count, bytes)}</span>
		{/if}

		{#if status}<span class="status">{@render status()}</span>{/if}

		<div class="controls">{@render controls?.()}</div>
	</div>

	{#if lede}
		<p class="lede">{@render lede()}</p>
	{/if}
</header>

<style>
	.page-header {
		padding-block-end: 0;
	}

	.row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.lede {
		max-width: 60ch;
		margin: var(--space-1) 0 0;
		font: var(--text-body);
		color: var(--sift-ink-3);
	}

	.page-header.inset {
		padding: var(--space-6) var(--space-6) var(--page-gap);
	}

	.page-header.lettered {
		padding-inline-end: var(--space-5);
	}

	h1 {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-block-size: var(--control-height);
		align-self: flex-start;
		margin: 0;
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
		color: var(--sift-ink);
	}

	h2 {
		min-block-size: var(--control-height);
		display: flex;
		align-items: center;
		align-self: flex-start;
		margin: 0;
		font: var(--text-h2);
		letter-spacing: var(--tracking-h2);
		color: var(--sift-ink);
	}

	h1 :global(.icon) {
		color: var(--sift-ink-3);
	}

	.count {
		padding: var(--space-half) var(--space-2);
		border-radius: var(--radius-full);
		background: var(--sift-surface-3);
		color: var(--sift-ink-3);
		font: var(--text-label);
		font-variant-numeric: tabular-nums;
	}

	.status {
		display: contents;
	}

	.controls {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		margin-left: auto;
		flex-wrap: wrap;
		justify-content: flex-end;
	}

	@media (min-width: 768px) and (not ((pointer: coarse) and (max-height: 500px) and (max-width: 1023px))) {
		.tabbed .controls {
			flex: 1 1 0%;
			min-block-size: var(--control-height);
			min-inline-size: var(--tab-box-floor);
		}
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.row {
			flex-wrap: wrap;
		}

		.status:has(> :global([data-stands-for-days])) {
			display: flex;
			flex: 1 0 100%;
			flex-wrap: wrap;
			align-items: center;
			gap: var(--space-3);
		}

		.controls {
			flex: 1 0 100%;
			margin-left: 0;
			justify-content: flex-end;
		}

		.controls:empty {
			display: none;
		}

		.tabbed .controls,
		.tabbed .controls:empty {
			display: flex;
			min-block-size: var(--control-height);
		}
	}

	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		.row {
			flex-wrap: nowrap;
		}

		.status:has(> :global([data-stands-for-days])) {
			display: contents;
		}

		h1 {
			font: var(--text-h2);
			letter-spacing: var(--tracking-h2);
		}

		.controls {
			flex: 0 1 auto;
			min-inline-size: 0;
			margin-left: auto;
		}

		.tabbed .controls {
			flex: 1 1 0%;
			min-inline-size: var(--tab-box-floor);
		}
	}
</style>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no card in it, and there is nothing for one to do. */
	import type { Snippet } from 'svelte';
	import { pressOnCard, type CardOpens } from '$lib/components/common/card-press';
	import Panel from '$lib/components/common/Panel.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';

	interface Props {
		children: Snippet;
		unsettled?: boolean;
		question?: Snippet;
		detail?: Snippet;
		answers?: Snippet;
		detailLines?: number;
		opens?: CardOpens;
		linked?: boolean;
	}

	let {
		children,
		unsettled = false,
		question,
		detail,
		answers,
		detailLines = 0,
		opens,
		linked = false
	}: Props = $props();
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<!-- svelte-ignore a11y_click_events_have_key_events: the keyboard reaches what this opens through
the card's own button or link. -->
<div
	class="card"
	class:unsettled
	class:opens={opens !== undefined}
	onclick={(event) => pressOnCard(event, opens)}
>
	<Panel inset="md" corner="lg" edge={false} gap="sm">
		{@render children()}
		{#if question || answers}
			<div class="foot">
				{#if question}
					<SectionHeading band href={linked && typeof opens === 'string' ? opens : undefined}>
						{@render question()}
					</SectionHeading>
				{/if}
				{#if detail}
					<p class="detail" style:--detail-lines={detailLines || null}>{@render detail()}</p>
				{/if}
				{@render answers?.()}
			</div>
		{/if}
	</Panel>
</div>

<style>
	.card {
		display: grid;
		min-inline-size: 0;
		--card-actions-justify: flex-start;
		--card-actions-push: 0;
	}

	.card :global(.panel) {
		display: flex;
		flex-direction: column;
		transition: outline-color var(--dur-instant) var(--ease);
	}

	.foot {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: auto;
		min-inline-size: 0;
	}

	.detail {
		margin: 0;
		min-block-size: calc(var(--detail-lines, 0) * 1lh);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		overflow-wrap: anywhere;
	}

	.card.opens {
		cursor: pointer;
		transition:
			transform var(--dur-fast) var(--ease),
			box-shadow var(--dur-fast) var(--ease);
		border-radius: var(--radius-lg);
	}

	.card.opens:hover {
		transform: translateY(var(--lift-y));
		box-shadow: var(--elev-tile-lift);
	}

	.card.opens:hover :global(.panel) {
		background: var(--sift-card-hover-layer), var(--sift-card-fill);
		--sift-line: var(--sift-card-hover-line);
	}

	.card.opens:active:not(:has(a:active, button:active)) {
		transform: none;
	}

	.card.opens:active:not(:has(a:active, button:active)) :global(.panel) {
		background: var(--sift-card-press-layer), var(--sift-card-fill);
	}

	.card.unsettled :global(.panel) {
		outline: 1px dashed var(--sift-line-strong);
		outline-offset: -1px;
	}
</style>

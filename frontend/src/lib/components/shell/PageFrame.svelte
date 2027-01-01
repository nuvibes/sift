<script lang="ts">
	import { type Snippet } from 'svelte';

	import Breadcrumbs, { type Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import { appears } from '$lib/shell/motion.svelte';
	import { ownsTheBackdrop } from './backdrop';
	import { scrollingBody } from './page-scroll';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { filterStrip } from './filter-strip.svelte';
	import { pageTrail } from './trail.svelte';

	interface Props {
		crumbs?: Crumb[];
		header?: Snippet;
		tools?: Snippet;
		children: Snippet;
		footer?: Snippet;
		bleed?: boolean;
		measure?: boolean;
		fillBody?: boolean;
		label?: string;
		onbody?: (parts: { scroller: HTMLElement; content: HTMLElement }) => (() => void) | void;
		arrival?: () => unknown;
		floating?: Snippet;
	}

	let {
		crumbs,
		header,
		tools,
		children,
		footer,
		bleed = false,
		measure = false,
		fillBody = false,
		label,
		onbody,
		arrival,
		floating
	}: Props = $props();

	const trailed = $derived(crumbs !== undefined && crumbs.length > 1);

	const banded = $derived(trailed && phoneWidth.yes);
	const me = Symbol('frame');
	$effect(() => {
		if (!trailed || phoneWidth.yes || !crumbs) return;
		pageTrail.say(me, crumbs);
		return () => pageTrail.unsay(me);
	});

	let scroller = $state<HTMLElement | null>(null);
	let content = $state<HTMLElement | null>(null);

	let standingOn = $state<string | null>(null);
	ownsTheBackdrop({ stand: (picture) => (standingOn = picture) });

	$effect(() => {
		if (!scroller || !content) return;
		return onbody?.({ scroller, content }) ?? undefined;
	});

	$effect(() => {
		if (!scroller) return;
		return scrollingBody(scroller);
	});

	const leadScrolls = $derived(phoneWidth.yes && (phoneWidth.sideways || !fillBody));

	$effect(() => (phoneWidth.sideways ? filterStrip.take(me) : undefined));
</script>

<div
	class="frame"
	class:trailed={banded}
	class:on-a-picture={standingOn !== null}
	aria-label={label}
>
	{#if standingOn !== null}
		<div class="frame-backdrop" aria-hidden="true">
			<img class="backdrop-picture" src={standingOn} alt="" draggable="false" decoding="async" />
		</div>
	{/if}

	{#snippet lead()}
		{#if banded && crumbs}
			<div class="frame-trail"><Breadcrumbs {crumbs} /></div>
		{/if}

		{#if header}
			<div class="frame-header">{@render header()}</div>
		{/if}

		{#if tools}
			<div class="frame-tools">{@render tools()}</div>
		{/if}
	{/snippet}

	{#if !leadScrolls}{@render lead()}{/if}

	<div class="frame-body-slot">
		<Scroller viewportClass="frame-body" onviewport={(element) => (scroller = element)}>
			{#if phoneWidth.sideways}
				<div class="frame-lead">
					{@render lead()}
					{@render filterStrip.in(me)?.()}
				</div>
			{:else if leadScrolls}{@render lead()}{/if}
			<div
				class="frame-body-inner"
				class:bleed
				class:measure
				class:fill={fillBody}
				bind:this={content}
				{@attach appears(arrival)}
			>
				{@render children()}
			</div>
		</Scroller>
	</div>

	{#if footer}
		<div class="frame-footer">{@render footer()}</div>
	{/if}

	{@render floating?.()}
</div>

<style>
	.frame {
		display: grid;
		grid-template-rows: auto auto auto minmax(0, 1fr) auto;
		grid-template-columns: minmax(0, 1fr);
		grid-template-areas:
			'trail'
			'header'
			'tools'
			'body'
			'footer';
		block-size: 100%;
		min-block-size: 0;
		flex: 1;
		position: relative;
	}

	.frame-backdrop {
		grid-column: 1;
		grid-row: 1 / -1;
		position: relative;
		overflow: hidden;
		pointer-events: none;
	}

	.frame-backdrop::after {
		content: '';
		position: absolute;
		inset: 0;
		background: linear-gradient(to bottom, var(--sift-bg), var(--band-scrim) 20%);
	}

	.backdrop-picture {
		position: absolute;
		inset: calc(-2 * var(--band-blur));
		inline-size: calc(100% + 4 * var(--band-blur));
		block-size: calc(100% + 4 * var(--band-blur));
		object-fit: cover;
		object-position: center;
		filter: blur(var(--band-blur));
		opacity: var(--band-picture);
	}

	.frame.on-a-picture .frame-trail,
	.frame.on-a-picture .frame-header,
	.frame.on-a-picture .frame-tools {
		--sift-ink-3: var(--sift-ink-2);
	}

	.frame-header {
		grid-area: header;
		padding: var(--page-pad) var(--page-pad) var(--page-gap);
		position: relative;
	}

	.frame-trail {
		grid-area: trail;
		min-block-size: calc(var(--page-pad) + var(--space-3));
		padding-inline: var(--page-pad);
		display: grid;
		align-content: end;
		position: relative;
	}

	.frame-header {
		padding-block-start: var(--page-pad);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.frame-header {
			padding-block-start: calc(var(--page-pad) + var(--space-3) + var(--space-1));
		}

		.frame.trailed .frame-header {
			padding-block-start: var(--space-1);
		}
	}

	.frame-tools {
		grid-area: tools;
		padding-inline: var(--page-pad);
		padding-block-end: var(--page-gap);
		position: relative;
	}

	.frame-body-slot {
		grid-area: body;
		min-block-size: 0;
	}

	.frame-body-inner {
		padding-inline: var(--page-pad);
		padding-block-end: var(--page-pad);
	}

	.frame-body-inner.fill {
		min-block-size: 100%;
		display: flex;
		flex-direction: column;
	}

	.frame-body-inner.fill > :global(*) {
		flex: 1;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.frame:not(:has(> .frame-footer)) .frame-body-inner {
			padding-block-end: 0;
		}
	}

	.frame-body-inner.bleed {
		padding-inline: 0;
	}

	.frame-footer {
		grid-area: footer;
		padding-inline: var(--page-pad);
	}

	.frame:has(> .frame-footer) {
		--frame-footer: var(--page-footer-height);
	}

	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		.frame-lead {
			display: flex;
			flex-wrap: wrap;
			align-items: center;
			column-gap: var(--space-3);
			padding-inline: var(--page-pad);
		}

		.frame-lead > .frame-trail,
		.frame-lead > .frame-tools {
			flex: 0 0 100%;
			min-inline-size: 0;
			padding-inline: 0;
		}

		.frame .frame-lead > .frame-header {
			flex: 1 1 auto;
			min-inline-size: 0;
			max-inline-size: 100%;
			padding: 0;
		}

		.frame-footer {
			grid-area: body;
			position: relative;
			z-index: 1;
			align-self: end;
			justify-self: center;
			padding-inline: 0;
		}

		.frame-footer::before {
			content: '';
			position: absolute;
			z-index: -1;
			inset-block: var(--space-1);
			inset-inline: 0;
			border-radius: var(--radius-md);
			background: var(--sift-scrim-strong);
		}

		.frame:has(> .frame-footer) .frame-body-inner {
			padding-block-end: var(--page-footer-height);
		}
	}

	.frame-body-inner.measure > :global(*) {
		max-inline-size: var(--page-measure);
		margin-inline: auto;
	}
</style>

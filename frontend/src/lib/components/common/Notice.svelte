<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Notice',
		category: 'surface',
		role: 'something new after an update, or why a thing is off: one sentence and one action, shown once per User',
		basis: 'composes:ShellBanner,TipCard,Button',
		states: ['new', 'off', 'across the top', 'beside a control']
	} satisfies DesignEntry;

	export type NoticeTone = 'new' | 'off';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it is drawn on ShellBanner and TipCard, which say why. */
	import Button from './Button.svelte';
	import ShellBanner from './ShellBanner.svelte';
	import TipCard from './TipCard.svelte';
	import { givePressSize } from './press-size';
	import type { TipSide } from './tip-place';

	givePressSize('small');

	interface Props {
		badge: string;
		tone?: NoticeTone;
		sentence: string;
		action: string;
		onaction: () => void;
		onclose: () => void;
		anchor?: HTMLElement | null;
		placement?: TipSide;
	}

	let {
		badge,
		tone = 'new',
		sentence,
		action,
		onaction,
		onclose,
		anchor = null,
		placement = 'bottom'
	}: Props = $props();

	const id = $props.id();

	function onkeydown(event: KeyboardEvent) {
		if (event.key !== 'Escape') return;
		event.stopPropagation();
		onclose();
	}
</script>

<svelte:window {onkeydown} />

{#snippet presses()}
	<div class="foot">
		<Button tone="quiet" onclick={onclose}>Not now</Button>
		<Button tone="primary" onclick={onaction}>{action}</Button>
	</div>
{/snippet}

{#if anchor}
	<TipCard {anchor} {placement} role="status" kind="notice" labelledby={id}>
		<span class="badge over" data-tone={tone}>{badge}</span>
		<p {id}>{sentence}</p>
		{@render presses()}
	</TipCard>
{:else}
	<ShellBanner testId="notice" wraps action={presses}>
		<span class="badge" data-tone={tone}>{badge}</span>
		{sentence}
	</ShellBanner>
{/if}

<style>
	.badge {
		display: inline-block;
		margin-inline-end: var(--space-2);
		padding: var(--space-1) var(--space-2);
		border-radius: var(--radius-full);
		font: var(--text-micro);
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--sift-accent-text);
		background: color-mix(in srgb, var(--sift-accent) 22%, transparent);
	}

	.badge.over {
		margin-inline-end: 0;
		margin-block-end: var(--space-2);
	}

	.badge[data-tone='off'] {
		color: var(--sift-warn);
		background: color-mix(in srgb, var(--sift-warn) 18%, transparent);
	}

	p {
		margin: 0 0 var(--space-3);
	}

	.foot {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		margin-inline-start: auto;
		gap: var(--space-2);
	}
</style>

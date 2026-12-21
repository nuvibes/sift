<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Notice',
		category: 'surface',
		role: 'something new after an update, or why a thing is off: one sentence and one action, shown once per User',
		basis: 'composes:TipCard,Button',
		states: ['new', 'off', 'in the corner', 'beside a control']
	} satisfies DesignEntry;

	/** What the small word over the sentence says: new, or something is off. */
	export type NoticeTone = 'new' | 'off';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it is drawn on TipCard, which says why.
	 *
	 * A status region read once when it appears, never on a later render; Escape and Not now close
	 * it for good, the action closes it and goes where the thing is settled.
	 */
	import Button from './Button.svelte';
	import TipCard from './TipCard.svelte';
	import { givePressSize } from './press-size';
	import type { TipSide } from './tip-place';

	/* A card that is itself small: its presses are the small ones (`press-size`). */
	givePressSize('small');

	interface Props {
		/** The word over the sentence: "New in 0.2.7", "Needs a tunnel". */
		badge: string;
		tone?: NoticeTone;
		/** One sentence. */
		sentence: string;
		/** The one action, named by what it does. */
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

<TipCard {anchor} {placement} role="status" kind="notice" labelledby={id}>
	<span class="badge" data-tone={tone}>{badge}</span>
	<p {id}>{sentence}</p>
	<div class="foot">
		<Button tone="quiet" onclick={onclose}>Not now</Button>
		<Button tone="primary" onclick={onaction}>{action}</Button>
	</div>
</TipCard>

<style>
	.badge {
		display: inline-block;
		margin-block-end: var(--space-2);
		padding: var(--space-1) var(--space-2);
		border-radius: var(--radius-full);
		font: var(--text-micro);
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--sift-accent-text);
		background: color-mix(in srgb, var(--sift-accent) 22%, transparent);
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
		justify-content: center;
		gap: var(--space-2);
	}
</style>

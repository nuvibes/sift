<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'GuideStep',
		category: 'surface',
		role: 'one stop of a short tour, pointing at a real control: a heading, one sentence, how far along, Dismiss, Back and Next',
		basis: 'composes:TipCard,Button',
		states: ['first step', 'a middle step', 'last step', 'flipped at an edge']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it is drawn on TipCard, which says why; a bits-ui Dialog traps focus.
	 *
	 * A dialog that does not trap: nothing behind it is dimmed or held, and Tab leaves it for the
	 * page. Next takes focus as it opens, so Enter walks the tour; the arrow keys walk it too and
	 * Escape, the x and Dismiss end it.
	 */
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';

	import Button from './Button.svelte';
	import TipCard from './TipCard.svelte';
	import Tooltip from './Tooltip.svelte';
	import type { TipSide } from './tip-place';

	interface Props {
		mark: IconName;
		heading: string;
		sentence: string;
		/** Which step this is, from 0, of `count`. */
		at: number;
		count: number;
		anchor: HTMLElement | null;
		placement?: TipSide;
		onnext: () => void;
		onback: () => void;
		ondismiss: () => void;
	}

	let {
		mark,
		heading,
		sentence,
		at,
		count,
		anchor,
		placement = 'bottom',
		onnext,
		onback,
		ondismiss
	}: Props = $props();

	const id = $props.id();
	const last = $derived(at + 1 >= count);
	let next = $state<HTMLElement | undefined>();

	$effect(() => {
		void at;
		next?.querySelector('button')?.focus();
	});

	/* The key that closed what covered the step is not the step's to answer. */
	const drawnAt = new Event('drawn').timeStamp;

	/* Escape from anywhere; the arrows only from inside the step, so the page keeps its own. */
	function onkeydown(event: KeyboardEvent) {
		if (event.timeStamp < drawnAt) return;
		const inside = !!(event.target as HTMLElement | null)?.closest?.('[data-guide-step]');
		if (event.key === 'Escape') ondismiss();
		else if (!inside) return;
		else if (event.key === 'ArrowRight') onnext();
		else if (event.key === 'ArrowLeft') onback();
		else return;
		event.preventDefault();
		event.stopPropagation();
	}
</script>

<svelte:window {onkeydown} />

<TipCard {anchor} {placement} role="dialog" kind="step" labelledby={id}>
	<div data-guide-step>
		<div class="head">
			<span class="mark" aria-hidden="true"><Icon name={mark} size={16} /></span>
			<span class="title" {id}>{heading}</span>
			<Tooltip label="Dismiss">
				<Button tone="ghost" icon="close" aria-label="Dismiss" onclick={ondismiss} />
			</Tooltip>
		</div>
		<p>{sentence}</p>
		<div class="foot">
			<span class="dots" aria-label="Step {at + 1} of {count}" role="img">
				{#each Array.from({ length: count }, (_, i) => i) as one (one)}
					<i class:now={one === at}></i>
				{/each}
			</span>
			<Button tone="quiet" onclick={ondismiss}>Dismiss</Button>
			{#if at > 0}
				<Button tone="secondary" onclick={onback}>Back</Button>
			{/if}
			<span class="next" bind:this={next}>
				<Button tone="primary" onclick={onnext}>{last ? 'Done' : 'Next'}</Button>
			</span>
		</div>
	</div>
</TipCard>

<style>
	.head {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin-block-end: var(--space-2);
	}

	.mark {
		display: grid;
		place-items: center;
		flex: none;
		inline-size: var(--space-6);
		block-size: var(--space-6);
		border-radius: var(--radius-full);
		color: var(--sift-accent-text);
		background: color-mix(in srgb, var(--sift-accent) 22%, transparent);
	}

	.title {
		flex: 1;
		font: var(--text-h3);
	}

	p {
		margin: 0 0 var(--space-3);
		color: var(--sift-ink-2);
	}

	.foot {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.dots {
		display: flex;
		flex: 1;
		gap: var(--space-1);
	}

	.dots i {
		inline-size: var(--space-1);
		block-size: var(--space-1);
		border-radius: var(--radius-full);
		background: color-mix(in srgb, var(--sift-ink-3) 45%, transparent);
	}

	.next {
		display: contents;
	}

	.dots i.now {
		background: var(--sift-accent-text);
	}
</style>

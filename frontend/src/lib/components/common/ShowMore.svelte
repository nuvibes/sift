<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ShowMore',
		category: 'composition',
		role: 'the presses under a long list that draw as many again and fold it back to the first few',
		basis: 'composes:Button',
		states: [
			'the first few',
			'part way',
			'the last few left',
			'every one drawn',
			'read a page at a time'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it has no such primitive; this is two Buttons and a count.
	 * Under a long list: "Show N more" adds as many as are drawn (N is what that press adds), "Show
	 * fewer" goes back to the first few, and the count says how many of how many are drawn. Drawn
	 * only where the list holds more than the first few. The count lives in `FirstFew`. */
	import { tick } from 'svelte';

	import { counted } from '$lib/entity/entity-counts';
	import Button from './Button.svelte';
	import { FIRST_FEW } from './first-few';
	import { nextStep, type Stepping } from './show-more.svelte';

	interface Props {
		/** The list's stepping: a `FirstFew`, or a store that reads its rows itself. */
		of: Stepping;
		/** What the rows are, plural ("devices"), said after the count; unset under a heading
		 * that already names them. */
		noun?: string;
		/** Off where the count would crowd the list, as under a filter's values. */
		count?: boolean;
	}

	let { of: stepping, noun, count = true }: Props = $props();

	const step = $derived(nextStep(stepping));
	const folds = $derived(stepping.shown > FIRST_FEW);

	let row = $state<HTMLElement>();
	let busy = $state(false);

	function press(which: 'more' | 'fewer'): void {
		row?.querySelector<HTMLElement>(`[data-step="${which}"]`)?.focus({ preventScroll: true });
	}

	async function more(): Promise<void> {
		const asked = stepping.more();
		// Busy only while a page is being read; a list held whole opens at once.
		if (asked) {
			busy = true;
			try {
				await asked;
			} finally {
				busy = false;
			}
		}
		await tick();
		// The last step took its own press away: the one left is Show fewer.
		if (nextStep(stepping) === 0) press('fewer');
	}

	async function fewer(): Promise<void> {
		stepping.fewer();
		await tick();
		press('more');
		// The list shrank under the pointer: bring its first few back into view above the presses.
		if (row && !inView(row)) row.scrollIntoView?.({ block: 'end' });
	}

	function inView(element: HTMLElement): boolean {
		const box = element.getBoundingClientRect();
		return box.top >= 0 && box.bottom <= window.innerHeight;
	}
</script>

{#if stepping.total > FIRST_FEW}
	<div class="show-more" bind:this={row}>
		{#if step > 0}
			<Button tone="ghost" data-step="more" {busy} onclick={() => void more()}>
				Show {counted(step)} more
			</Button>
		{/if}
		{#if folds}
			<Button tone="ghost" data-step="fewer" onclick={() => void fewer()}>Show fewer</Button>
		{/if}
		{#if count}
			<span class="count" aria-live="polite">
				{counted(stepping.shown)} of {counted(stepping.total)}{noun ? ` ${noun}` : ''}
			</span>
		{/if}
	</div>
{/if}

<style>
	.show-more {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		padding-block: var(--space-2);
	}

	.count {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		font-variant-numeric: tabular-nums;
	}
</style>

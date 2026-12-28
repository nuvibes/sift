<script lang="ts">
	/* NOT ON THE GALLERY: it stands against the edge of a phone's wall in name order, and is
	   nothing without one. */

	/*
	 * WHY NOT BITS-UI: a letter is far shorter than a finger, so the whole edge is one press that a
	 * finger slides along, which no primitive is. Kept from a screen reader: the wall's search box
	 * finds a name by its letters.
	 */

	/* A to Z down the right edge of a phone's wall in name order: the letter under the finger is
	 * named beside it, and letting go goes to the first name that starts with it. */
	interface Props {
		/** The names run Z to A, so the letters do. */
		backwards?: boolean;
		onjump: (letter: string) => void;
	}

	let { backwards = false, onjump }: Props = $props();

	const letters = $derived.by(() => {
		const all = ['#', ...'ABCDEFGHIJKLMNOPQRSTUVWXYZ'];
		return backwards ? all.reverse() : all;
	});

	let at = $state<number | null>(null);

	function under(event: PointerEvent & { currentTarget: HTMLElement }): number {
		const box = event.currentTarget.getBoundingClientRect();
		const down = box.height > 0 ? (event.clientY - box.top) / box.height : 0;
		return Math.min(letters.length - 1, Math.max(0, Math.floor(down * letters.length)));
	}

	function take(event: PointerEvent & { currentTarget: HTMLElement }): void {
		event.preventDefault();
		event.currentTarget.setPointerCapture?.(event.pointerId);
		at = under(event);
	}

	function slide(event: PointerEvent & { currentTarget: HTMLElement }): void {
		if (at !== null) at = under(event);
	}

	function drop(): void {
		if (at === null) return;
		const letter = letters[at];
		at = null;
		onjump(letter);
	}
</script>

<div
	role="presentation"
	class="letters"
	aria-hidden="true"
	onpointerdown={take}
	onpointermove={slide}
	onpointerup={drop}
	onpointercancel={() => (at = null)}
>
	{#each letters as letter, index (letter)}
		<span class="letter" class:under={index === at}>{letter}</span>
	{/each}
	{#if at !== null}
		<span class="bubble" style:inset-block-start="{((at + 0.5) / letters.length) * 100}%">
			{letters[at]}
		</span>
	{/if}
</div>

<style>
	/* In the room the wall keeps at its edge (`EntityGrid.indexed`), clear of the position line. */
	.letters {
		position: absolute;
		inset-block: var(--space-2) calc(var(--frame-footer, 0px) + var(--space-2));
		inset-inline-end: 0;
		display: flex;
		flex-direction: column;
		inline-size: var(--space-8);
		touch-action: none;
		user-select: none;
	}

	.letter {
		flex: 1;
		min-block-size: 0;
		display: flex;
		align-items: center;
		justify-content: center;
		color: var(--sift-ink-2);
		font: var(--text-micro);
		/* The edge is shared out between them, however short it is. */
		line-height: 1;
	}

	.letter.under {
		color: var(--sift-accent-text);
	}

	.bubble {
		position: absolute;
		inset-inline-end: calc(100% + var(--space-3));
		display: flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--touch-target);
		block-size: var(--touch-target);
		transform: translateY(-50%);
		border: 1px solid var(--border);
		border-radius: var(--radius-full);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
		box-shadow: var(--elev-2);
		font: var(--text-h2);
	}
</style>

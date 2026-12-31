<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'HeldRoom',
		category: 'surface',
		role: 'a part of a page kept as tall, while it is read again, as it last stood',
		basis: 'own',
		states: ['as tall as what stands in it', 'held at the height it last stood']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a box that keeps a height has no behaviour, and the library ships behaviour. */

	/* NOT ON THE GALLERY: it draws nothing of its own. It stands around a part of a page whose
	 * height is the read's answer (rows that wrap, a sentence that grows, a press that comes or
	 * not) and keeps that part, while it is read again, exactly as tall as it stood when this
	 * browser last drew it at this width. See `rememberedRoom`: a number of pixels and nothing
	 * else, so no word and no thing is drawn from it. With nothing kept the part is as tall as
	 * what stands in it. */
	import type { Snippet } from 'svelte';

	import { rememberRoom, rememberedRoom } from '$lib/shell/remembered.svelte';

	interface Props {
		/** A name for this part, the key its height is kept under. */
		what: string;
		/** The part is being read: what stands in it now is on its way. */
		waiting: boolean;
		children: Snippet;
	}

	let { what, waiting, children }: Props = $props();

	let box = $state<HTMLElement>();
	const kept = $derived(waiting ? (rememberedRoom(what)?.[0] ?? null) : null);

	/* The real part's height, each time it changes: a sentence that grows a line is kept too. */
	$effect(() => {
		const part = box;
		if (waiting || !part || typeof ResizeObserver === 'undefined') return;
		const seen = new ResizeObserver(() => {
			if (part.offsetHeight > 0) rememberRoom(what, part.offsetHeight);
		});
		seen.observe(part);
		return () => seen.disconnect();
	});
</script>

<div
	class:exact={kept !== null}
	bind:this={box}
	style:block-size={kept === null ? null : `${kept}px`}
>
	{@render children()}
</div>

<style>
	/* Neither taller nor shorter than it stood: what is on its way is cut at that line. */
	.exact {
		overflow: clip;
	}
</style>

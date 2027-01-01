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

	/* NOT ON THE GALLERY: it draws nothing of its own. */
	import type { Snippet } from 'svelte';

	import { rememberRoom, rememberedRoom } from '$lib/shell/remembered.svelte';

	interface Props {
		what: string;
		waiting: boolean;
		children: Snippet;
	}

	let { what, waiting, children }: Props = $props();

	let box = $state<HTMLElement>();
	const kept = $derived(waiting ? (rememberedRoom(what)?.[0] ?? null) : null);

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
	.exact {
		overflow: clip;
	}
</style>

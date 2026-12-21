<script lang="ts">
	/*
	 * A Hint on something that is not a control, a figure or a task's name: a small press at its
	 * end wears it, so a keyboard reaches it as a pointer does. A press holds it up; Escape and
	 * leaving let it go.
	 */
	import type { Snippet } from 'svelte';
	import { Button, Hint } from '$lib/components/common';

	interface Props {
		heading: string;
		sentence?: string;
		/** The sentence where the server sends it as pieces. */
		rich?: Snippet;
		/** The press's name: the heading, or the heading and more. */
		label?: string;
	}

	let { heading, sentence = '', rich, label = heading }: Props = $props();

	let held = $state(false);
</script>

<Hint {heading} {sentence} {rich} {held}>
	<Button
		tone="ghost"
		size="small"
		icon="info"
		aria-label={label}
		onclick={() => (held = !held)}
		onkeydown={(event: KeyboardEvent) => {
			if (event.key === 'Escape') held = false;
		}}
		onblur={() => (held = false)}
	/>
</Hint>

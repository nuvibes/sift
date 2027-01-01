<script lang="ts">
	import type { Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { givePressSize } from '$lib/components/common/press-size';

	interface Props {
		heading: string;
		sentence?: string;
		rich?: Snippet;
		label?: string;
	}

	let { heading, sentence = '', rich, label = heading }: Props = $props();

	let held = $state(false);

	givePressSize('small');
</script>

<Hint {heading} {sentence} {rich} {held}>
	<Button
		tone="ghost"
		icon="info"
		aria-label={label}
		onclick={() => (held = !held)}
		onkeydown={(event: KeyboardEvent) => {
			if (event.key === 'Escape') held = false;
		}}
		onblur={() => (held = false)}
	/>
</Hint>

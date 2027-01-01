<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Toggle',
		category: 'control',
		role: 'something pressed to be one way or the other, that holds which way it is',
		basis: 'bits-ui:Toggle',
		states: ['off', 'on']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { Toggle } from 'bits-ui';

	interface Props {
		pressed?: boolean;
		onchange?: (pressed: boolean) => void;
		label: string;
		class?: string;
		children: Snippet;
	}

	let {
		pressed = $bindable(false),
		onchange,
		label,
		class: caller = '',
		children
	}: Props = $props();
</script>

<Toggle.Root bind:pressed onPressedChange={(next: boolean) => onchange?.(next)} aria-label={label}>
	{#snippet child({ props })}
		<button {...props} class="toggle {caller}">
			{@render children()}
		</button>
	{/snippet}
</Toggle.Root>

<style>
	.toggle {
		border: 0;
		padding: 0;
		background: none;
		color: inherit;
		font: inherit;
		cursor: pointer;
	}

	.toggle:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
</style>

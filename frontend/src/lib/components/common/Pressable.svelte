<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Pressable',
		category: 'primitive',
		role: 'a surface that is itself the control: a real button with none of the dressing',
		basis: 'site:<button>',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: the site element already does all of it. */

	import type { Snippet } from 'svelte';
	import type { HTMLButtonAttributes } from 'svelte/elements';

	interface Props extends HTMLButtonAttributes {
		children: Snippet;
		picked?: boolean;
		feedback?: 'lift' | 'wash' | 'none';
		radius?: 'sm' | 'md' | 'lg' | 'full';
		pad?: 'none' | 'sm';
		class?: string;
	}

	let {
		children,
		picked = false,
		feedback = 'lift',
		radius = 'lg',
		pad = 'none',
		type = 'button',
		class: extra = '',
		...rest
	}: Props = $props();
</script>

<button
	{type}
	class="pressable {feedback} r-{radius} p-{pad} {extra}"
	class:picked
	aria-pressed={picked ? 'true' : undefined}
	{...rest}
>
	{@render children()}
</button>

<style>
	.pressable {
		position: relative;
		display: block;
		margin: 0;
		padding: 0;
		border: 0;
		background: none;
		color: inherit;
		font: inherit;
		text-align: inherit;
		cursor: pointer;
		transition:
			transform var(--dur-fast) var(--ease),
			background-color var(--dur-instant) var(--ease),
			box-shadow var(--dur-fast) var(--ease);
	}

	.r-sm {
		border-radius: var(--radius-sm);
	}
	.r-md {
		border-radius: var(--radius-md);
	}
	.r-lg {
		border-radius: var(--radius-lg);
	}
	.r-full {
		border-radius: var(--radius-full);
	}

	.p-sm {
		padding: var(--space-1);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.pressable {
			user-select: none;
		}

		.pressable::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}

	.pressable:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.lift:hover:not(:disabled) {
		transform: scale(var(--lift-scale));
	}

	.wash:hover:not(:disabled) {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	.lift:active:not(:disabled) {
		transform: scale(var(--press-scale));
	}

	.wash:active:not(:disabled) {
		background-color: color-mix(in srgb, currentColor var(--layer-pressed), transparent);
	}

	.pressable:disabled {
		cursor: default;
		opacity: var(--disabled-opacity);
	}

	.picked {
		box-shadow: var(--selected-ring);
	}

	.picked:focus-visible {
		box-shadow: var(--selected-ring), var(--focus-ring);
	}

	:global(:root[data-motion='reduce']) .pressable {
		transition: none;
	}

	:global(:root[data-motion='reduce']) .lift:hover:not(:disabled),
	:global(:root[data-motion='reduce']) .lift:active:not(:disabled) {
		transform: none;
	}
</style>

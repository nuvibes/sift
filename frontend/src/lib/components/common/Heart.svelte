<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Heart',
		category: 'primitive',
		role: 'the favorite mark, whose state the server owns',
		basis: 'site:<button>',
		states: ['off', 'on', 'pending']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: Toggle owns its pressed state and this one must not. */
	import { onDestroy, untrack } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';

	interface Props {
		favorite: boolean;
		onchange?: (favorite: boolean) => void;
		size?: 16 | 18 | 20;
		grounded?: boolean;
		words?: string;
	}

	let { favorite, onchange, size = 18, grounded = false, words }: Props = $props();

	let popped = $state(false);
	// svelte-ignore state_referenced_locally: the value AT MOUNT is exactly what is wanted: a heart
	let was = favorite;
	let settle: ReturnType<typeof setTimeout> | null = null;

	const POP_MS = 260;

	$effect(() => {
		const now = favorite;
		untrack(() => {
			if (now && !was) kick();
			was = now;
		});
	});

	function kick() {
		if (settle) clearTimeout(settle);
		popped = true;
		settle = setTimeout(() => (popped = false), POP_MS);
	}

	onDestroy(() => {
		if (settle) clearTimeout(settle);
	});

	function toggle(event: MouseEvent) {
		event.stopPropagation();
		onchange?.(!favorite);
	}
</script>

<button
	type="button"
	class="heart mark-press"
	class:on={favorite}
	class:grounded
	class:popped
	onclick={toggle}
	aria-pressed={favorite}
	aria-label={favorite ? 'Remove from favorites' : 'Add to favorites'}
>
	<Icon name="favorite" filled={favorite} {size} />
	{#if words}<span class="words">{words}</span>{/if}
</button>

<style>
	.heart {
		display: grid;
		place-items: center;
		border: 0;
		background: transparent;
		cursor: pointer;
		--mark-press-hover: var(--sift-heart);
	}

	.heart.on {
		color: var(--sift-heart);
	}

	.words {
		color: var(--sift-ink);
	}

	.heart:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.heart.popped {
		animation: pop var(--dur-base) var(--ease-spring);
	}

	:global(:root[data-motion='reduce']) .heart.popped {
		animation: none;
	}
	.grounded {
		background: var(--sift-scrim);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:where(.heart) {
			position: relative;
		}

		.heart::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}
</style>

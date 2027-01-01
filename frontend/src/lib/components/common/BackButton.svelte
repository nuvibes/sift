<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'BackButton',
		category: 'primitive',
		role: 'the one way back to the screen before this one, as a link or a button',
		basis: 'site:<a>',
		states: ['link', 'button']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no back button in it. */

	interface Props {
		to?: string;
		label: string;
		onback?: () => void;
	}

	let { to, label, onback }: Props = $props();

	import Icon from '$lib/components/Icon.svelte';
	import { returnTo } from '$lib/shell/navigation.svelte';

	function goBack() {
		if (onback) {
			onback();
			return;
		}
		history.back();
	}

	function returnInstead(event: MouseEvent) {
		if (to) returnTo(event, to);
	}
</script>

{#if to && !onback}
	<a class="back" href={to} onclick={returnInstead}>
		<Icon name="arrow_back" size={18} />
		{label}
	</a>
{:else}
	<button type="button" class="back" onclick={goBack}>
		<Icon name="arrow_back" size={18} />
		{label}
	</button>
{/if}

<style>
	.back {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-1) var(--space-2);
		margin-inline-start: calc(var(--space-2) * -1);
		border: 0;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		text-decoration: none;
		cursor: pointer;
		transition:
			color var(--dur-instant) var(--ease),
			background var(--dur-instant) var(--ease);
	}

	@media (hover: hover) {
		.back:hover {
			background: var(--sift-surface-3);
			color: var(--sift-ink);
		}
	}

	.back:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	:global(:root[data-motion='reduce']) .back {
		transition: none;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.back {
			min-block-size: var(--touch-target);
		}
	}
</style>

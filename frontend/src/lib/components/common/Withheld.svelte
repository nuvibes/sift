<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Withheld',
		category: 'primitive',
		role: 'the picture area of a thing Sift is keeping from view, drawn as a blurred ground with the Hidden mark',
		basis: 'composes:Icon',
		states: ['withheld']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no such primitive: this is a blurred ground and a mark, shape and colour only. */
	import Icon from '$lib/components/Icon.svelte';

	interface Props {
		label?: string;
	}

	let { label }: Props = $props();
</script>

<span class="withheld">
	<Icon name="visibility_off" size={34} filled {label} />
</span>

<style>
	.withheld {
		position: relative;
		display: grid;
		place-items: center;
		inline-size: 100%;
		block-size: 100%;
		overflow: hidden;
		color: var(--sift-ink-3);
	}

	.withheld::before {
		content: '';
		position: absolute;
		inset: calc(var(--blur-glass) * -3);
		background: var(--frost-picture), var(--sift-surface-3);
		filter: blur(var(--blur-glass));
	}

	.withheld > :global(*) {
		position: relative;
	}
</style>

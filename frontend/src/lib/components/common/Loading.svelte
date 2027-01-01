<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Loading',
		category: 'composition',
		role: 'the one busy region of a page on its way, filled to the foot with placeholders',
		basis: 'own',
		states: ['a page', 'a part of a page']
	} satisfies DesignEntry;

	const drawn = $state<symbol[]>([]);
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing to behave. */
	import { onDestroy, type Snippet } from 'svelte';

	import { centred } from './centred';

	interface Props {
		children: Snippet;
		label?: string;
		scope?: 'page' | 'part';
	}

	let { children, label = 'Loading', scope = 'page' }: Props = $props();

	const me = Symbol('loading');
	drawn.push(me);
	onDestroy(() => {
		const at = drawn.indexOf(me);
		if (at >= 0) drawn.splice(at, 1);
	});
	const first = $derived(drawn[0] === me);
</script>

<div
	class="loading"
	class:page={scope === 'page'}
	role={first ? 'status' : undefined}
	aria-busy={first ? 'true' : undefined}
	aria-label={first ? label : undefined}
	{@attach scope === 'page' ? centred : null}
>
	{@render children()}
</div>

<style>
	.loading {
		min-inline-size: 0;
	}

	.page {
		block-size: var(--empty-room, auto);
		min-block-size: calc(4 * var(--space-12));
		overflow: clip;
	}
</style>

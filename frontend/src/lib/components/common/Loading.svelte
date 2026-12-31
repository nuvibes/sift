<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Loading',
		category: 'composition',
		role: 'the one busy region of a page on its way, filled to the foot with placeholders',
		basis: 'own',
		states: ['a page', 'a part of a page']
	} satisfies DesignEntry;

	/* Every one drawn now, oldest first. Only the first says it is busy: a page whose parts are read
	   apart is still one page on its way, and is announced once. */
	const drawn = $state<symbol[]>([]);
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing to behave. It is a live region and the room it fills. */
	import { onDestroy, type Snippet } from 'svelte';

	import { centred } from './centred';

	interface Props {
		/** The placeholders, at the size of what is coming. */
		children: Snippet;
		/** What is being waited for, for a screen reader. */
		label?: string;
		/** `page` fills to the foot of what scrolls and cuts the rest; `part` is as tall as its own. */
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

	/* The room `centred` measured, and never less than a few rows where a long header takes it. */
	.page {
		block-size: var(--empty-room, auto);
		min-block-size: calc(4 * var(--space-12));
		overflow: clip;
	}
</style>

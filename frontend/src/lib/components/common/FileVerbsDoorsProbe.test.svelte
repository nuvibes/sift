<script lang="ts">
	import FileVerbs from './FileVerbs.svelte';
	import type { Selection } from './selection.svelte';
	import type { Verb } from './verbs';
	import type { Actionable } from '$lib/grid/actions.svelte';

	interface Doors {
		bar: (ids: string[]) => Verb[];
		menu: (ids: string[], subjectId?: string) => Verb[];
	}

	interface Props {
		items: Actionable[];
		selection: Selection;
		ondoors: (doors: Doors) => void;
	}

	let { items, selection, ondoors }: Props = $props();
</script>

<FileVerbs {items} around={{ selection }}>
	{#snippet children(verbs)}
		{@const handed = ondoors({ bar: verbs.bar, menu: verbs.menu })}
		{handed ?? ''}
	{/snippet}
</FileVerbs>

<script lang="ts">
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import VerbButtons from '$lib/components/common/VerbButtons.svelte';
	import VerbMore from '$lib/components/common/VerbMore.svelte';
	import type { Selection } from '$lib/components/common/selection.svelte';
	import { barShape } from '$lib/components/common/verbs';
	import { entityVerbs, type EntityVerbHandlers } from '$lib/components/entity/verbs';
	import { session } from '$lib/shell/session.svelte';

	interface Props {
		selection: Selection;
		order: () => string[];
		noun: string;
		plural?: string;
		showingHidden?: boolean;
		rating?: number | null;
		pinned?: boolean;
		favorite?: boolean;
		editable?: boolean;
		handlers: EntityVerbHandlers;
		enrichBoxes?: readonly { word: string; name: string }[];
	}

	let {
		selection,
		order,
		noun,
		plural,
		showingHidden = false,
		rating = null,
		pinned = false,
		favorite = false,
		editable,
		handlers,
		enrichBoxes = []
	}: Props = $props();

	const shape = $derived(
		barShape(
			entityVerbs({
				isAdmin: session.isAdmin,
				showingHidden,
				rating,
				pinned,
				favorite,
				...(editable === undefined ? {} : { editable }),
				handlers,
				enrichBoxes,
				count: selection.count
			})
		)
	);
	const on = $derived(selection.ordered(order()));
</script>

<ActionBar count={selection.count} {noun} {plural} onclear={() => selection.clear()}>
	{#snippet actions()}
		<VerbButtons ids={on} verbs={shape.named} />
	{/snippet}
	{#snippet overflow()}
		<VerbMore ids={on} verbs={shape.rest} {noun} {plural} door={shape.door} />
	{/snippet}
</ActionBar>

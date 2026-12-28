<script lang="ts">
	/* A file's name and the marks beside it, on the line its verbs stand on in a wide window. */
	import type { components } from '$lib/api/schema';
	import { SharingMark } from '$lib/components/common';
	import EnrichmentMarks from '$lib/components/entity/EnrichmentMarks.svelte';
	import Copyable from '$lib/components/record/Copyable.svelte';

	interface Props {
		file: components['schemas']['AssetDetail'];
		/** Its name, or null where it has none and its id stands in. */
		label: string | null;
		/** Opens the sharing panel; absent where there is no sharing verb, and the mark is plain. */
		onshare?: () => void;
	}

	let { file, label, onshare }: Props = $props();
</script>

<div class="named">
	<!-- The name is the control: pressing it copies it (`Copyable`), and it is the one thing in the
	     row that gives ground (`shrinks`). -->
	<div class="name">
		<Copyable text={label ?? file.id} what="The file name" class="filename" shrinks />
	</div>
	<!-- Which passes wrote to this file, beside its name, by the marks every page wears. -->
	<EnrichmentMarks sources={file.enriched_by ?? []} />
	<!-- Who else can see this, as the mark every tile draws; pressing it opens the sharing panel. -->
	<SharingMark
		file
		shared={file.shared}
		restricted={file.restricted}
		shared_here={file.shared_here}
		restricted_here={file.restricted_here}
		guests_off={file.guests_off}
		hidden={file.hidden}
		onopen={onshare}
		onhidden={onshare}
	/>
</div>

<style>
	/* The name and its marks: `flex: 1 1 0` and no minimum keep a long name off a second row. */
	.named {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		flex: 1 1 0;
		min-inline-size: 0;
	}

	/* Only the name gives ground; the marks are fixed-size glyphs. `.name` wins on specificity. */
	.named > :global(*) {
		flex: none;
	}

	.named > .name {
		display: flex;
		align-items: center;
		flex: 1 1 0;
		min-inline-size: 0;
	}

	/* One line with an ellipsis, at a control's ink. `:global`: the class is handed to `Pressable`. */
	.named :global(.filename) {
		display: block;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font: var(--text-body);
		color: var(--sift-ink-2);
		text-align: start;
	}
</style>

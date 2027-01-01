<script lang="ts">
	import type { components } from '$lib/api/schema';
	import SharingMark from '$lib/components/common/SharingMark.svelte';
	import EnrichmentMarks from '$lib/components/entity/EnrichmentMarks.svelte';
	import Copyable from '$lib/components/record/Copyable.svelte';

	interface Props {
		file: components['schemas']['AssetDetail'];
		label: string | null;
		onshare?: () => void;
	}

	let { file, label, onshare }: Props = $props();
</script>

<div class="named">
	<div class="name">
		<Copyable text={label ?? file.id} what="The filename" class="filename" shrinks />
	</div>
	<EnrichmentMarks sources={file.enriched_by ?? []} />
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
	.named {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		flex: 1 1 0;
		min-inline-size: 0;
	}

	.named > :global(*) {
		flex: none;
	}

	.named > .name {
		display: flex;
		align-items: center;
		flex: 1 1 0;
		min-inline-size: 0;
	}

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

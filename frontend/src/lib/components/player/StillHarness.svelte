<script lang="ts">
	import MediaStage from './MediaStage.svelte';
	import StillView from './StillView.svelte';

	let {
		id = 'asset-1',
		mediaType = 'image',
		compact = false,
		onprevious,
		onnext,
		onplayedthrough,
		reachedByRun = false,
		held,
		mayNotDraw = false
	}: {
		id?: string;
		mediaType?: string;
		compact?: boolean;
		onprevious?: () => void;
		onnext?: () => void;
		onplayedthrough?: () => void;
		reachedByRun?: boolean;
		held?: boolean;
		mayNotDraw?: boolean;
	} = $props();
</script>

<MediaStage>
	{#snippet media()}
		<StillView
			{id}
			{mediaType}
			{compact}
			{onprevious}
			{onnext}
			{onplayedthrough}
			{reachedByRun}
			{held}
			{mayNotDraw}
		/>
	{/snippet}
</MediaStage>

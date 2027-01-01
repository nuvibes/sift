<script lang="ts">
	import ReconcilePanel from '$lib/components/organize/ReconcilePanel.svelte';
	import { waitingText } from '$lib/entity/reconcile.svelte';

	interface Props {
		subject: string;
		localId: string;
		onchange?: (waiting: number, boxes: string[]) => void;
		onwritten?: () => void;
	}

	let { subject, localId, onchange, onwritten }: Props = $props();

	let waiting = $state(0);
	let boxes = $state<string[]>([]);
</script>

<div class="disagrees" class:none={waiting === 0}>
	{#if waiting > 0}
		<p class="how-many">
			{waitingText(waiting, boxes)}
		</p>
	{/if}
	<ReconcilePanel
		{subject}
		{localId}
		onchange={(found, named) => {
			waiting = found;
			boxes = named;
			onchange?.(found, named);
		}}
		{onwritten}
	/>
</div>

<style>
	.disagrees {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.none {
		display: contents;
	}

	.how-many {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>

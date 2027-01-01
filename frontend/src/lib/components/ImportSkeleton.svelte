<script lang="ts">
	import Skeleton from '$lib/components/common/Skeleton.svelte';

	interface Props {
		name?: string;
	}

	let { name }: Props = $props();
</script>

<div class="skeleton" role="img" aria-label={name ? `Importing ${name}` : 'Importing'}>
	<Skeleton shape="block" />

	<span class="status" aria-hidden="true">
		<span class="dot"></span>
		Importing&hellip;
	</span>
</div>

<style>
	.skeleton {
		position: relative;
		aspect-ratio: 1;
		border-radius: var(--radius-lg);
		overflow: hidden;
	}

	.status {
		position: absolute;
		inset-inline: 0;
		bottom: var(--space-3);
		display: flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.dot {
		width: var(--space-2);
		height: var(--space-2);
		border-radius: var(--radius-full);
		background: var(--sift-warn);
	}
</style>

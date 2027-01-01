<script lang="ts">
	import Mark from '$lib/brand/Mark.svelte';
	import Wordmark from '$lib/brand/Wordmark.svelte';

	interface Props {
		variant?: 'lockup' | 'mark';
		height?: number;
	}

	let { variant = 'lockup', height = 28 }: Props = $props();
</script>

<span class="logo" role="img" aria-label="Sift">
	{#if variant === 'lockup'}
		<Wordmark {height} />
	{:else}
		<Mark {height} />
	{/if}
</span>

<style>
	.logo {
		display: inline-flex;
		color: var(--sift-ink);
		user-select: none;
	}
</style>

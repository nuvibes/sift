<script lang="ts">
	import Covered from '$lib/components/common/Covered.svelte';
	import Toggle from '$lib/components/common/Toggle.svelte';

	interface Props {
		address: string;
		what: string;
	}

	let { address, what }: Props = $props();

	let shown = $state(false);

	const scheme = $derived(address.match(/^[a-z][a-z0-9+.-]*:\/\//i)?.[0] ?? '');
	const bare = $derived(address.slice(scheme.length));

	const joiner = $derived(bare.includes('.') ? '.' : ':');
	const parts = $derived(bare.split(joiner));
	const head = $derived(scheme + (parts[0] ?? bare));
	const rest = $derived(parts.slice(1).join(joiner));
</script>

{#if rest}
	<span class="exit">
		<Toggle
			bind:pressed={shown}
			class="address"
			label={shown ? `Hide the rest of ${what}` : `Show the whole of ${what}`}
		>
			<span>{head}{joiner}</span><Covered {shown}>{rest}</Covered>
		</Toggle>
	</span>
{:else}
	<span class="address plain">{address}</span>
{/if}

<style>
	.exit :global(.address),
	.address {
		color: var(--sift-ink-3);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		cursor: pointer;
		white-space: nowrap;
		transition: color var(--dur-instant) var(--ease);
	}

	.plain {
		cursor: default;
	}

	.exit :global(.address:hover) {
		color: var(--sift-ink-2);
		text-decoration: underline;
	}

	.exit :global(.address:focus-visible) {
		border-radius: var(--radius-sm);
	}
</style>

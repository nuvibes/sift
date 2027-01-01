<script lang="ts">
	/* NOT ON THE GALLERY: drawn there on the envelope, which wears it. */
	import { badgeOf } from './messages-words';

	let { unread }: { unread: number } = $props();
</script>

{#if unread > 0}
	<span class="badge" aria-hidden="true"><span>{badgeOf(unread)}</span></span>
{/if}

<style>
	.badge {
		display: grid;
		place-items: center;
		min-inline-size: var(--space-4);
		block-size: var(--space-4);
		border-radius: var(--radius-full);
		background: var(--sift-accent);
		color: var(--primary-foreground);
		font: var(--text-micro);
		font-variant-numeric: tabular-nums;
	}

	.badge > span {
		margin-inline: calc(var(--space-1) / 2);
	}
</style>

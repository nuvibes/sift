<script lang="ts">
	/* NOT ON THE GALLERY: drawn there on the envelope, which wears it.
	 *
	 * How many messages are unread, in the accent, and nothing at nought. Out of a screen reader's
	 * way: what wears it says the count in its own name.
	 */
	import { badgeOf } from './messages-words';

	let { unread }: { unread: number } = $props();
</script>

{#if unread > 0}
	<span class="badge" aria-hidden="true"><span>{badgeOf(unread)}</span></span>
{/if}

<style>
	/* Tabular, since it changes. */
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

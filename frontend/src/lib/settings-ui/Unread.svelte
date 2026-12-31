<script lang="ts">
	/* WHY NOT BITS-UI: there is no skeleton in it, and nothing here is pressed. */

	/* NOT ON THE GALLERY: it is one block in a row's control column, and the gallery shows the
	 * block it is made of under Skeleton. */

	/* The value or the control a read has yet to bring, in a row whose name and help are known
	 * before the read and so are drawn for real. */
	import { Skeleton } from '$lib/components/common';

	let { of = 'control' }: { of?: 'control' | 'fact' | 'line' } = $props();
</script>

{#if of === 'line'}
	<span class="line" aria-hidden="true"><Skeleton /></span>
{:else}
	<span class="unread" class:fact={of === 'fact'} aria-hidden="true">
		<Skeleton shape="block" fill />
	</span>
{/if}

<style>
	.unread {
		display: block;
		inline-size: calc(2 * var(--space-12));
		block-size: var(--control-height);
		border-radius: var(--radius-md);
	}

	.fact {
		inline-size: calc(var(--space-12) + var(--space-6));
		block-size: 1lh;
		font: var(--text-body);
	}

	/* The line a row says under itself, as tall as its words. */
	.line {
		display: grid;
		align-items: center;
		inline-size: 60%;
		block-size: 1lh;
		font: var(--text-body-sm);
	}

	/* On a phone the control stands where that line would. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.line {
			display: none;
		}
	}
</style>

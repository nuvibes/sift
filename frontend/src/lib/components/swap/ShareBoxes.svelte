<script lang="ts">
	/*
	 * NOT ON THE GALLERY: one tick with its line, drawn inside the two forms that start a swap, and
	 * `Checkbox` has its own entry.
	 */
	/* Whether a swap's offer carries stash-box ids, and what that is for. */
	import { Checkbox } from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';

	interface Props {
		on: boolean;
	}

	let { on = $bindable() }: Props = $props();
</script>

<div class="share">
	<!-- On a phone the whole line is the tick's press. -->
	<svelte:element this={phoneWidth.yes ? 'label' : 'span'} class="ticked">
		<Checkbox
			state={on ? 'on' : 'off'}
			label="Include stash-box IDs"
			onchange={(next) => (on = next === 'on')}
		/>
		<span>Include stash-box IDs</span>
	</svelte:element>
	<p>
		Include each Person's stash-box IDs, so the other person's Sift can match People more accurately
		than by name.
	</p>
</div>

<style>
	.share {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.ticked {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.ticked {
			min-block-size: var(--touch-target);
		}
	}

	p {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>

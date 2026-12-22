<script lang="ts">
	/*
	 * NOT ON THE GALLERY: one tick with its line, drawn inside the two forms that start a swap, and
	 * `Checkbox` has its own entry.
	 */
	/* Whether a swap's offer carries stash-box ids, and what that is for. */
	import { Checkbox } from '$lib/components/common';

	interface Props {
		on: boolean;
	}

	let { on = $bindable() }: Props = $props();
</script>

<div class="share">
	<span class="ticked">
		<Checkbox
			state={on ? 'on' : 'off'}
			label="Share stash-box ids"
			onchange={(next) => (on = next === 'on')}
		/>
		<span>Share stash-box ids</span>
	</span>
	<p>
		Tick to send each person's stash-box ids, so the other person's Sift can match people by id and
		not only by name.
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

	p {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>

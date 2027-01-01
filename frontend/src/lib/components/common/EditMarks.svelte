<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'EditMarks',
		category: 'composition',
		role: 'one value edited where it stands, with a cross and a tick inside its box to cancel or keep it',
		basis: 'composes:Pressable,Icon',
		states: ['editing', 'keeping', 'a list or a paragraph']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no such primitive: this is two presses laid inside a field's edge, shape and position only. */

	import type { Snippet } from 'svelte';

	import Icon from '$lib/components/Icon.svelte';
	import Pressable from './Pressable.svelte';

	interface Props {
		oncancel: () => void;
		onkeep: () => void;
		cancelLabel: string;
		keepLabel: string;
		wide?: boolean;
		busy?: boolean;
		children: Snippet;
	}

	let {
		oncancel,
		onkeep,
		cancelLabel,
		keepLabel,
		wide = false,
		busy = false,
		children
	}: Props = $props();
</script>

<div class="edit-marks" class:wide data-unfinished>
	{@render children()}
	<span class="marks">
		<Pressable
			pad="sm"
			feedback="none"
			radius="sm"
			disabled={busy}
			onclick={oncancel}
			aria-label={cancelLabel}
		>
			<Icon name="close" size={16} />
		</Pressable>
		<Pressable
			class="accept"
			pad="sm"
			feedback="none"
			radius="sm"
			disabled={busy}
			onclick={onkeep}
			aria-label={keepLabel}
		>
			<Icon name="check" size={16} />
		</Pressable>
	</span>
</div>

<style>
	.edit-marks {
		position: relative;
		display: flex;
		align-items: center;
		min-inline-size: 0;
	}

	.edit-marks:not(.wide) :global(:is(.text-input, input, select)) {
		padding-inline-end: calc(var(--space-8) + var(--space-4));
	}

	.marks {
		position: absolute;
		inset-inline-end: var(--space-1);
		inset-block: 0;
		display: flex;
		align-items: center;
		margin-block: auto;
		color: var(--sift-ink-2);
	}

	.edit-marks.wide {
		flex-direction: column;
		align-items: stretch;
	}

	.wide .marks {
		position: static;
		justify-content: flex-end;
	}

	.marks :global(.pressable) {
		transition: color var(--dur-instant) var(--ease);
	}

	.marks :global(.pressable:hover:not(:disabled)) {
		color: var(--sift-ink);
	}

	.marks :global(.accept:hover:not(:disabled)) {
		color: var(--sift-accent-text);
	}
</style>

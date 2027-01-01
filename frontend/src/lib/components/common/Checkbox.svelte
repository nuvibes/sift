<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Checkbox',
		category: 'control',
		role: 'a yes, a no, or a some-of-them, with its label',
		basis: 'bits-ui:Checkbox',
		states: ['unchecked', 'checked', 'indeterminate', 'partly', 'disabled', 'bare']
	} satisfies DesignEntry;

	export type CheckState = 'off' | 'on' | 'out' | 'partly';
</script>

<script lang="ts">
	import { Checkbox } from 'bits-ui';

	interface Props {
		state?: CheckState;
		onchange?: (next: CheckState, event?: MouseEvent) => void;
		label?: string;
		disabled?: boolean;
		mark?: boolean;
		bare?: boolean;
	}

	let {
		state = 'off',
		onchange,
		label,
		disabled = false,
		mark = false,
		bare = false
	}: Props = $props();

	const next = $derived<CheckState>(
		state === 'off' ? 'on' : state === 'on' ? 'out' : state === 'partly' ? 'on' : 'off'
	);
</script>

{#if bare}
	<span
		class="bare"
		class:on={state === 'on'}
		class:out={state === 'out'}
		class:partly={state === 'partly'}
		aria-hidden="true"
	>
		<span class="mark"></span>
	</span>
{:else if mark}
	<span
		class="box"
		class:on={state === 'on'}
		class:out={state === 'out'}
		class:partly={state === 'partly'}
		aria-hidden="true"
	>
		<span class="mark"></span>
	</span>
{:else}
	<Checkbox.Root
		checked={state === 'on'}
		indeterminate={state === 'out' || state === 'partly'}
		{disabled}
		aria-label={label}
		onclick={(event: MouseEvent) => {
			event.preventDefault();
			onchange?.(next, event);
		}}
	>
		{#snippet child({ props })}
			<button
				{...props}
				class="box"
				class:on={state === 'on'}
				class:out={state === 'out'}
				class:partly={state === 'partly'}
			>
				<span class="mark" aria-hidden="true"></span>
			</button>
		{/snippet}
	</Checkbox.Root>
{/if}

<style>
	.box,
	.bare {
		display: inline-grid;
		box-sizing: border-box;
		place-items: center;
		flex: none;
		inline-size: var(--space-4);
		block-size: var(--space-4);
	}

	.box {
		--box-ground: var(--sift-surface-2);
		padding: 0;
		border: 1px solid var(--sift-line-strong);
		border-radius: var(--radius-sm);
		background-color: var(--box-ground);
		cursor: pointer;
		transition:
			background var(--dur-instant) var(--ease),
			border-color var(--dur-instant) var(--ease);
	}

	.box:hover:not(:disabled) {
		border-color: var(--sift-ink-3);
		background-color: color-mix(in srgb, var(--sift-ink) var(--layer-hover), var(--box-ground));
	}

	.box:active:not(:disabled) {
		background-color: color-mix(in srgb, var(--sift-ink) var(--layer-pressed), var(--box-ground));
	}

	.box:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.box:disabled {
		cursor: default;
		opacity: var(--disabled-opacity);
	}

	.box.on {
		--box-ground: var(--sift-accent);
		border-color: var(--sift-accent);
	}

	.box.out {
		--box-ground: var(--sift-bad-bg);
		border-color: var(--sift-bad);
	}

	.box.partly {
		--box-ground: var(--sift-accent-bg);
		border-color: var(--sift-accent);
	}

	.mark {
		inline-size: 5px;
		block-size: 9px;
		border: 2px solid var(--sift-accent-text);
		border-block-start: 0;
		border-inline-start: 0;
		rotate: 45deg;
		translate: 0 -1px;
		opacity: 0;
	}

	.on .mark {
		opacity: 1;
	}

	.out .mark,
	.partly .mark {
		inline-size: var(--space-2);
		block-size: 0;
		border: 0;
		border-block-start: 2px solid var(--sift-bad);
		rotate: none;
		translate: none;
		opacity: 1;
	}

	.box.partly .mark {
		border-block-start-color: var(--sift-accent-text);
	}

	.bare.on .mark {
		border-color: var(--sift-accent);
	}

	.bare.partly .mark {
		border-block-start-color: var(--sift-ink-3);
	}

	:global(:root[data-motion='reduce']) .box {
		transition: none;
	}
</style>

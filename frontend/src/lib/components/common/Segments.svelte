<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Segments',
		category: 'control',
		role: 'one of a few short answers side by side in one switch, picked like radio buttons',
		basis: 'bits-ui:RadioGroup',
		states: ['one chosen', 'none chosen', 'in force from elsewhere', 'outranked', 'disabled']
	} satisfies DesignEntry;

	export interface Segment {
		value: string;
		label: string;
		/** `yes` gives and `no` forbids, in the accent and in red; unset is the resting answer. */
		tone?: 'yes' | 'no';
	}
</script>

<script lang="ts">
	/* A few answers that exclude each other, all in view, each a finger's height on a phone. */
	import { RadioGroup } from 'bits-ui';

	interface Props {
		segments: readonly Segment[];
		/** The chosen one; a value naming none of them lights none. */
		value: string;
		/** The answer in force where something else decides it: tinted, as no press here undoes it. */
		inForce?: string;
		/** Names the group for a screen reader. */
		label: string;
		disabled?: boolean;
		onchange: (value: string) => void;
	}

	let { segments, value, inForce = value, label, disabled = false, onchange }: Props = $props();
</script>

<RadioGroup.Root
	bind:value={() => value, onchange}
	{disabled}
	orientation="horizontal"
	aria-label={label}
>
	{#snippet child({ props })}
		<div {...props} class="segments" class:outranked={inForce !== value}>
			{#each segments as segment (segment.value)}
				<RadioGroup.Item value={segment.value}>
					{#snippet child({ props: item })}
						<button
							{...item}
							class="segment {segment.tone ?? ''}"
							class:reached={segment.value === inForce && inForce !== value}
						>
							{segment.label}
						</button>
					{/snippet}
				</RadioGroup.Item>
			{/each}
		</div>
	{/snippet}
</RadioGroup.Root>

<style>
	.segments {
		display: flex;
		flex: none;
		max-inline-size: 100%;
		border-radius: var(--radius-md);
		background: var(--sift-surface-3);
	}

	.segment {
		min-block-size: var(--control-height);
		padding-inline: var(--space-2);
		border: 0;
		border-radius: var(--radius-md);
		background: none;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		white-space: nowrap;
		cursor: pointer;
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	@media (hover: hover) {
		.segment:not([aria-checked='true']):hover:not(:disabled) {
			background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
		}
	}

	.segment[aria-checked='true'] {
		background: var(--sift-surface-1);
		color: var(--sift-ink);
	}

	.segment.yes[aria-checked='true'] {
		background: var(--sift-accent);
		color: var(--primary-foreground);
	}

	.segment.no[aria-checked='true'] {
		background: var(--sift-bad);
		color: var(--destructive-foreground);
	}

	/* Chosen here and deciding nothing. */
	.outranked .segment[aria-checked='true'] {
		background: var(--sift-surface-1);
		color: var(--sift-ink-3);
	}

	.segment.reached {
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}

	.segment.no.reached {
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}

	.segment:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.segment:disabled {
		opacity: var(--disabled-opacity);
		cursor: default;
	}
</style>

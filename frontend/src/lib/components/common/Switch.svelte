<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Switch',
		category: 'control',
		role: 'on or off, with its label',
		basis: 'bits-ui:Switch',
		states: ['off', 'on', 'disabled']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { Switch } from 'bits-ui';

	interface Props {
		checked?: boolean;
		id?: string;
		describedBy?: string;
		disabled?: boolean;
		label?: string;
		onCheckedChange?: (checked: boolean) => void;
	}

	let {
		checked = $bindable(false),
		id,
		describedBy,
		disabled = false,
		label,
		onCheckedChange
	}: Props = $props();
</script>

<Switch.Root
	bind:checked
	{id}
	{disabled}
	{onCheckedChange}
	aria-label={label}
	aria-describedby={describedBy}
	class="switch"
>
	<Switch.Thumb class="ui-switch-thumb" />
</Switch.Root>

<style>
	:global(.switch) {
		inline-size: 36px;
		block-size: var(--space-5);
		padding: var(--space-half);
		border: 0;
		border-radius: var(--radius-full);
		background-color: var(--sift-surface-4);
		cursor: pointer;
		transition: background-color var(--dur-fast) var(--ease);
	}

	:global(.switch[data-state='checked']) {
		background-color: var(--sift-accent);
	}

	:global(.switch:hover:not(:disabled)) {
		background-color: color-mix(in srgb, var(--sift-ink) var(--layer-hover), var(--sift-surface-4));
	}

	:global(.switch[data-state='checked']:hover:not(:disabled)) {
		background-color: color-mix(in srgb, var(--sift-ink) var(--layer-hover), var(--sift-accent));
	}

	:global(.switch:active:not(:disabled)) {
		background-color: color-mix(
			in srgb,
			var(--sift-ink) var(--layer-pressed),
			var(--sift-surface-4)
		);
	}

	:global(.switch[data-state='checked']:active:not(:disabled)) {
		background-color: color-mix(in srgb, var(--sift-ink) var(--layer-pressed), var(--sift-accent));
	}

	:global(.switch:disabled) {
		cursor: not-allowed;
		opacity: var(--disabled-opacity);
	}

	:global(.switch:focus-visible) {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	:global(.ui-switch-thumb) {
		display: block;
		inline-size: var(--space-4);
		block-size: var(--space-4);
		border-radius: var(--radius-full);
		background: var(--sift-ink);
		transition: translate var(--dur-fast) var(--ease);
	}

	:global(.switch[data-state='checked'] .ui-switch-thumb) {
		translate: 16px 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(.switch) {
			--switch-track: calc(var(--touch-target) - var(--space-3));
			--switch-knob: calc(var(--switch-track) - var(--space-1));
			position: relative;
			inline-size: calc(var(--switch-knob) + var(--space-5) + var(--space-1));
			block-size: var(--switch-track);
		}

		:global(.switch)::before {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: 0;
		}

		:global(.ui-switch-thumb) {
			inline-size: var(--switch-knob);
			block-size: var(--switch-knob);
		}

		:global(.switch[data-state='checked'] .ui-switch-thumb) {
			translate: var(--space-5) 0;
		}
	}
</style>

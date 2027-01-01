<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PasswordInput',
		category: 'control',
		role: 'a password typed with a way to see it',
		basis: 'site:<input type=password>',
		states: ['hidden', 'shown']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no password field: PinInput is a different control for a different job. */
	import Icon from '$lib/components/Icon.svelte';

	interface Props {
		value: string;
		id?: string;
		describedBy?: string;
		invalid?: boolean;
		autocomplete?: 'new-password' | 'current-password' | 'off';
		placeholder?: string;
		name?: string;
	}

	let {
		value = $bindable(''),
		id,
		describedBy,
		invalid,
		autocomplete = 'new-password',
		placeholder,
		name
	}: Props = $props();

	let revealed = $state(false);
</script>

<div class="password">
	<!-- quirk: Svelte refuses bind:value on an input with a dynamic type -->
	<input
		{id}
		{name}
		{placeholder}
		{autocomplete}
		type={revealed ? 'text' : 'password'}
		aria-describedby={describedBy}
		aria-invalid={invalid ? 'true' : undefined}
		bind:value
	/>
	<button
		type="button"
		class="reveal"
		aria-pressed={revealed}
		onclick={() => (revealed = !revealed)}
	>
		<Icon
			name={revealed ? 'visibility_off' : 'visibility'}
			size={16}
			label={revealed ? 'Hide password' : 'Show password'}
		/>
	</button>
</div>

<style>
	.password {
		position: relative;
		display: block;
	}

	input:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.reveal {
		position: absolute;
		inset-block: 0;
		inset-inline-end: 0;
		display: grid;
		place-items: center;
		inline-size: var(--space-8);
		border: 0;
		border-radius: var(--radius-md);
		background: none;
		color: var(--sift-ink-3);
		cursor: pointer;
		transition:
			transform var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.reveal {
			inline-size: var(--touch-target);
		}

		input {
			padding-inline-end: var(--touch-target);
		}
	}

	input {
		inline-size: 100%;
		padding-inline-end: var(--space-8);
	}

	.reveal:hover,
	.reveal[aria-pressed='true'] {
		transform: scale(1.18);
		color: var(--sift-ink);
	}
</style>

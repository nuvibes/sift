<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'NarrowBox',
		category: 'control',
		role: 'the small text box that filters the list beside it',
		basis: 'site:<input>; composes:Pressable',
		states: ['empty', 'typed', 'medium']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a text box is the site's; there is nothing in the library for one to reach. */
	import type { HTMLInputAttributes } from 'svelte/elements';
	import Icon from '$lib/components/Icon.svelte';
	import Pressable from './Pressable.svelte';

	interface Props extends Omit<HTMLInputAttributes, 'value' | 'type' | 'size'> {
		value: string;
		label: string;
		size?: 'small' | 'medium';
		inset?: 'field' | 'row';
	}

	let {
		value = $bindable(''),
		label,
		size = 'small',
		inset = 'field',
		class: extra = '',
		onkeydown,
		...rest
	}: Props = $props();

	let field = $state<HTMLInputElement | null>(null);

	function empty(): void {
		if (!field) return;
		field.value = '';
		field.dispatchEvent(new Event('input', { bubbles: true }));
		field.focus();
	}

	function keydown(event: KeyboardEvent & { currentTarget: EventTarget & HTMLInputElement }): void {
		if (event.key === 'Escape' && event.currentTarget.value !== '') {
			event.preventDefault();
			event.stopPropagation();
			empty();
			return;
		}
		onkeydown?.(event);
	}
</script>

<div class="narrow-box {extra}">
	<input
		class="narrow"
		class:medium={size === 'medium'}
		class:row-inset={inset === 'row'}
		type="search"
		placeholder="Type to filter"
		aria-label={label}
		autocomplete="off"
		bind:this={field}
		bind:value
		{...rest}
		onkeydown={keydown}
	/>
	{#if value}
		<Pressable
			class="field-clear"
			pad="sm"
			feedback="none"
			radius="sm"
			onclick={empty}
			aria-label="Clear the search"
		>
			<Icon name="close" size={16} />
		</Pressable>
	{/if}
</div>

<style>
	.narrow-box {
		position: relative;
		display: flex;
		align-items: center;
	}

	:where(.narrow-box) {
		inline-size: 100%;
		min-inline-size: 0;
	}

	.narrow {
		inline-size: 100%;
		block-size: var(--inner-box);
		padding-inline: var(--space-2);
		padding-inline-end: calc(24px + var(--space-2) * 2);
		border: 1px solid var(--sift-line-strong);
		border-radius: var(--radius-md);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
		font: var(--text-label);
		transition: border-color var(--dur-instant) var(--ease);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.narrow {
			block-size: var(--control-height);
		}
	}

	.narrow:hover {
		border-color: var(--sift-ink-3);
	}

	.narrow::placeholder {
		color: var(--sift-ink-3);
	}

	.narrow:focus-visible {
		border-color: var(--sift-accent);
	}

	.narrow.row-inset {
		padding-inline-start: calc(var(--space-3) - 1px);
	}

	.narrow.medium {
		block-size: var(--control-height);
	}

	.narrow-box :global(.field-clear) {
		position: absolute;
		inset-inline-end: var(--space-2);
		inset-block: 0;
		margin-block: auto;
	}
</style>

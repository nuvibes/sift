<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'TextInput',
		category: 'control',
		role: 'a single line of text typed into a box: a name, an address, a search',
		basis: 'site:<input>',
		states: ['empty', 'typed', 'invalid', 'disabled', 'readonly']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a text box is the site's. */

	import type { HTMLInputAttributes } from 'svelte/elements';

	interface Props extends Omit<HTMLInputAttributes, 'value' | 'type'> {
		value?: string;
		element?: HTMLInputElement | null;
		type?: 'text' | 'search' | 'password' | 'email' | 'url' | 'number' | 'tel';
		describedBy?: string;
		invalid?: boolean;
	}

	let {
		value = $bindable(''),
		element = $bindable(null),
		type = 'text',
		describedBy,
		invalid = false,
		class: extra = '',
		...rest
	}: Props = $props();
</script>

<input
	class="text-input {extra}"
	{type}
	aria-describedby={describedBy}
	aria-invalid={invalid ? 'true' : undefined}
	bind:value
	bind:this={element}
	{...rest}
/>

<style>
	.text-input {
		inline-size: 100%;
		min-inline-size: 0;
	}
</style>

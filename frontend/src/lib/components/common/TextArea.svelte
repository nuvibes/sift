<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'TextArea',
		category: 'control',
		role: 'several lines of text typed into a box that grows: notes, a list of names, a template',
		basis: 'site:<textarea>',
		states: ['empty', 'typed', 'invalid', 'disabled']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a text area is the site's, for the reason `TextInput` gives: the library has nothing to add to typing several lines, and `app.css` dresses the element once. */

	import type { HTMLTextareaAttributes } from 'svelte/elements';

	interface Props extends Omit<HTMLTextareaAttributes, 'value'> {
		value?: string;
		element?: HTMLTextAreaElement | null;
		describedBy?: string;
		invalid?: boolean;
	}

	let {
		value = $bindable(''),
		element = $bindable(null),
		describedBy,
		invalid = false,
		class: extra = '',
		...rest
	}: Props = $props();
</script>

<textarea
	class="text-area {extra}"
	aria-describedby={describedBy}
	aria-invalid={invalid ? 'true' : undefined}
	bind:value
	bind:this={element}
	{...rest}></textarea>

<style>
	.text-area {
		inline-size: 100%;
		min-inline-size: 0;
	}
</style>

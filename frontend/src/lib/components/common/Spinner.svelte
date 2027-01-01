<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Spinner',
		category: 'primitive',
		role: 'a turning arc and a word for a screen reader, while something is in flight',
		basis: 'own',
		states: ['sm', 'md', 'lg']
	} satisfies DesignEntry;

	export type SpinnerSize = 10 | 12 | 16 | 20 | 28;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no spinner in it and there will not be. */

	interface Props {
		size?: SpinnerSize;
		label?: string;
	}

	let { size = 16, label }: Props = $props();
</script>

<span
	class="spinner size-{size}"
	role={label ? 'status' : undefined}
	aria-label={label}
	aria-hidden={label ? undefined : 'true'}
></span>

<style>
	.spinner {
		inline-size: var(--spinner-size);
		block-size: var(--spinner-size);
		border-width: var(--spinner-border);
		display: inline-block;
		flex: none;
		box-sizing: border-box;
		border-radius: var(--radius-full);
		border-style: solid;
		border-color: currentColor;
		border-inline-end-color: transparent;
		border-block-end-color: transparent;
		opacity: 0.9;
		animation: turn var(--dur-loop) linear infinite;
		vertical-align: -0.125em;
	}

	.size-10 {
		--spinner-size: 10px;
		--spinner-border: 1.5px;
	}

	.size-12 {
		--spinner-size: 12px;
		--spinner-border: 2px;
	}

	.size-16 {
		--spinner-size: 16px;
		--spinner-border: 2.5px;
	}

	.size-20 {
		--spinner-size: 20px;
		--spinner-border: 3px;
	}

	.size-28 {
		--spinner-size: 28px;
		--spinner-border: 4px;
	}

	:global(:root[data-motion='reduce']) .spinner {
		animation: none;
		border-color: currentColor;
		opacity: 0.5;
	}
</style>

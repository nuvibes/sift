<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<script lang="ts" module>
	/* WHY NOT BITS-UI: the library has no mark, and there is nothing for it to have. */
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'FaceMark',
		category: 'primitive',
		role: "a small accent glyph saying Sift is asking whose face it is, beside the name or on the face's card",
		basis: 'composes:Hint',
		states: ['medium', 'small', 'announced', 'decorative']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import Hint from './Hint.svelte';

	interface Props {
		size?: 'small' | 'medium';
		decorative?: boolean;
	}

	let { size = 'medium', decorative = false }: Props = $props();

	const WORDS = 'Needs your input';
</script>

<Hint heading={WORDS} sentence="Sift found this face, but needs you to confirm who it is.">
	<span class="face-mark" aria-hidden={decorative ? 'true' : undefined}>
		<Icon name="help" size={size === 'small' ? 14 : 16} label={decorative ? undefined : WORDS} />
	</span>
</Hint>

<style>
	.face-mark {
		display: inline-grid;
		place-items: center;
		padding: calc(var(--space-1) / 2);
		color: var(--sift-accent-text);
		pointer-events: auto;
	}
</style>

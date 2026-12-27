<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<script lang="ts" module>
	/* WHY NOT BITS-UI: the library has no mark, and there is nothing for it to have. This is a glyph
	with a tooltip, with no focus or state. */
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
	/* A face's one mark, the question, in the accent's text role. A named face wears none. */
	import Icon from '$lib/components/Icon.svelte';
	import Hint from './Hint.svelte';

	interface Props {
		/** `small` beside a name, `medium` on a card at the selection tick's size. */
		size?: 'small' | 'medium';
		/** Left out of what is read where the thing it sits on already says it. */
		decorative?: boolean;
	}

	let { size = 'medium', decorative = false }: Props = $props();

	/* The words every faces screen uses for the state. */
	const WORDS = 'Needs your input';
</script>

<Hint heading={WORDS} sentence="Sift found this face and needs you to say whose face it is.">
	<span class="face-mark" aria-hidden={decorative ? 'true' : undefined}>
		<Icon name="help" size={size === 'small' ? 14 : 16} label={decorative ? undefined : WORDS} />
	</span>
</Hint>

<style>
	/* The glyph and a half-step round it; it takes the pointer back for its tooltip. */
	.face-mark {
		display: inline-grid;
		place-items: center;
		padding: calc(var(--space-1) / 2);
		color: var(--sift-accent-text);
		pointer-events: auto;
	}
</style>

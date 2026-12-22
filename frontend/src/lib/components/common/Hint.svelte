<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Hint',
		category: 'primitive',
		role: 'what a control is or why it is greyed: a heading and one sentence, on hover and on focus',
		basis: 'composes:Tooltip',
		states: ['closed', 'open', 'on a grayed control', 'only its reason']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: it is the Tooltip, given a heading; bits-ui is behind neither.
	 *
	 * A Label that explains. It opens, flips, points and leaves exactly as a Label does, so it is a
	 * Label with a heading; nothing in it can be pressed, and a control wears a Hint or a Label,
	 * never both. With no sentence it is the control's Label: a control that greys now and then
	 * wears its name until it greys, and its name over the reason while it is greyed.
	 */
	import type { Snippet } from 'svelte';

	import Tooltip from './Tooltip.svelte';
	import type { TipSide } from './tip-place';

	interface Props {
		/** The thing's own name on screen. */
		heading: string;
		/** One sentence: what the thing is, or why it is greyed. */
		sentence?: string;
		/** Say nothing without a sentence, for a control whose own words are on screen. */
		onlyWhy?: boolean;
		/** The sentence where the server sends it as pieces, drawn with nothing pressable. */
		rich?: Snippet;
		placement?: TipSide;
		/** The colour the heading wears, where the heading is a status word. */
		tone?: 'share' | 'restrict' | 'both' | 'hidden';
		/** Fill the wrapper's width, for a control that stretches to its column. */
		stretch?: boolean;
		/** Let the control be squeezed below its content, for one that ellipsizes. */
		shrinks?: boolean;
		/** Shown while true, whatever the pointer and focus do. */
		held?: boolean;
		/** The id of a shortcut this control answers to, as on a Label. */
		shortcut?: string;
		shortcutAt?: number;
		children: Snippet;
	}

	let {
		heading,
		sentence = '',
		onlyWhy = false,
		rich,
		placement = 'top',
		tone,
		stretch = false,
		shrinks = false,
		held = false,
		shortcut,
		shortcutAt,
		children
	}: Props = $props();

	const explains = $derived(sentence !== '' || rich !== undefined);
</script>

<Tooltip
	label={explains ? sentence : onlyWhy ? '' : heading}
	heading={explains ? heading : undefined}
	{tone}
	{placement}
	{stretch}
	{shrinks}
	{held}
	{shortcut}
	{shortcutAt}
	detail={rich}
>
	{@render children()}
</Tooltip>

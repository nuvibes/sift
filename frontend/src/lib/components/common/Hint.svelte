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
	/* WHY NOT BITS-UI: it is the Tooltip, given a heading; bits-ui is behind neither. */
	import type { Snippet } from 'svelte';

	import Tooltip from './Tooltip.svelte';
	import type { TipSide } from './tip-place';

	interface Props {
		heading: string;
		sentence?: string;
		onlyWhy?: boolean;
		rich?: Snippet;
		placement?: TipSide;
		tone?: 'share' | 'restrict' | 'both' | 'hidden';
		stretch?: boolean;
		shrinks?: boolean;
		held?: boolean;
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

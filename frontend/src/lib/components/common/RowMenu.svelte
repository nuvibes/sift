<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'RowMenu',
		category: 'surface',
		role: 'the three-dot door on a row, and the rows behind it',
		basis: 'composes:MenuButton',
		states: ['closed', 'open']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* DRESSED BY: .ui-menu, button.more (MenuButton is the door (the trigger, the portal and the */
	/* WHY NOT BITS-UI: the door is bits-ui's DropdownMenu, one level down in `MenuButton`. */

	import type { Snippet } from 'svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import type { Verb } from '$lib/components/common/verbs';

	interface Props {
		verbs: readonly Verb[];
		ids: string[];
		label: string;
		disabled?: boolean;
		words?: string;
		heading?: string;
		extra?: Snippet;
		open?: boolean;
		portalTo?: Element | null;
	}

	let {
		verbs,
		ids,
		label,
		disabled = false,
		words,
		heading,
		extra,
		open = $bindable(false),
		portalTo = null
	}: Props = $props();
</script>

<MenuButton {label} {words} {disabled} {portalTo} bind:open>
	<VerbMenuItems {verbs} {ids} {heading} />
	{@render extra?.()}
</MenuButton>
